(() => {
  // --- Hız ayarları ----------------------------------------------------------
  // Bağlantı 'raw' serileştirmeyle kurulur: PeerJS'in varsayılan (binary) modu her
  // mesajı kendi içinde 16300 bayta bölüp BinaryPack ile yeniden kodluyor - telefon
  // CPU'sunda asıl darboğaz buydu. 'raw' modda veri doğrudan DataChannel'a gider.
  const MAX_CHUNK = 256 * 1024; // SCTP'nin izin verdiği tavan (Chrome/Safari: 262144)
  const FALLBACK_CHUNK = 64 * 1024; // maxMessageSize okunamazsa güvenli değer
  const BUFFER_HIGH = 8 * 1024 * 1024; // bu değeri aşınca gönderim duraklar (backpressure)
  const BUFFER_LOW = 4 * 1024 * 1024; // buna düşünce gönderime devam edilir
  const BLOB_FLUSH_BYTES = 8 * 1024 * 1024; // alıcıda bu kadar biriken parça Blob'a indirilir

  const views = {};
  ['init', 'pick', 'qr', 'offer', 'transfer', 'done', 'rejected', 'error'].forEach((name) => {
    views[name] = document.getElementById(`view-${name}`);
  });

  function show(name) {
    Object.values(views).forEach((el) => el.classList.add('hidden'));
    views[name].classList.remove('hidden');
  }

  function formatBytes(bytes) {
    if (!bytes) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB'];
    let i = 0;
    let n = bytes;
    while (n >= 1024 && i < units.length - 1) {
      n /= 1024;
      i++;
    }
    return `${n.toFixed(n < 10 && i > 0 ? 1 : 0)} ${units[i]}`;
  }

  function randomCode(len) {
    const chars = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
    let out = '';
    for (let i = 0; i < len; i++) out += chars[Math.floor(Math.random() * chars.length)];
    return out;
  }

  function showError(message) {
    if (message) document.getElementById('errorMsg').textContent = message;
    show('error');
  }

  // Aktarım tamamlandıktan (done) veya reddedildikten sonra WebRTC bağlantısı
  // kapansa/hata verse bile - karşı taraf sayfayı kapattığında bu olur - ekrandaki
  // sonucu (özellikle alıcıdaki galeri) bir hata ekranıyla ezmeyelim.
  function safeShowError(message) {
    if (views.done.classList.contains('hidden') && views.rejected.classList.contains('hidden')) {
      showError(message);
    }
  }

  // Telefonda konsola erişimimiz yok - beklenmeyen her hatayı ekranda göster.
  window.addEventListener('error', (e) => {
    showError(`Script hatası: ${e.message}`);
  });
  window.addEventListener('unhandledrejection', (e) => {
    const reason = e.reason && e.reason.message ? e.reason.message : String(e.reason);
    showError(`Script hatası (async): ${reason}`);
  });

  // --- Gönderme yardımcıları -------------------------------------------------

  // 'raw' modda kontrol mesajları JSON string, dosya verisi ArrayBuffer olarak gider;
  // alıcı ikisini tipine bakarak ayırır.
  function sendControl(conn, obj) {
    conn.send(JSON.stringify(obj));
  }

  // Gelen veri kontrol mesajı ise nesneye çevirir; dosya parçası (ikili) ise null döner.
  function parseControl(raw) {
    if (typeof raw !== 'string') return null;
    try {
      return JSON.parse(raw);
    } catch (e) {
      return null;
    }
  }

  // İlerleme çubuğunu parça başına değil, kare başına bir kez güncelle.
  let progressRatio = 0;
  let progressQueued = false;
  function scheduleProgress(ratio) {
    progressRatio = ratio;
    if (progressQueued) return;
    progressQueued = true;
    requestAnimationFrame(() => {
      progressQueued = false;
      document.getElementById('progressFill').style.width =
        `${Math.min(100, progressRatio * 100)}%`;
    });
  }

  // Tarayıcının izin verdiği en büyük mesaj boyutunu çalışma anında öğren - sabit
  // küçük bir değere gömmek yerine tavanı kullanmak parça sayısını (ve her parçanın
  // JS/SCTP ek yükünü) kat kat azaltıyor.
  function negotiateChunkSize(conn) {
    try {
      const max = conn.peerConnection.sctp.maxMessageSize;
      if (max > 0 && Number.isFinite(max)) return Math.min(max, MAX_CHUNK);
    } catch (e) { /* sctp okunamadı */ }
    return FALLBACK_CHUNK;
  }

  // Tampon doluysa bir Promise döner, değilse null - böylece normal akışta hiç
  // "await" (mikro-görev turu) maliyeti oluşmaz.
  function bufferFullPromise(dataChannel) {
    if (!dataChannel || dataChannel.bufferedAmount < BUFFER_HIGH) return null;
    return new Promise((resolve) => {
      dataChannel.bufferedAmountLowThreshold = BUFFER_LOW;
      const handler = () => {
        dataChannel.removeEventListener('bufferedamountlow', handler);
        resolve();
      };
      dataChannel.addEventListener('bufferedamountlow', handler);
    });
  }

  async function sendFile(conn, item, onProgress) {
    const file = item.file;
    sendControl(conn, { type: 'file-start', id: item.id, name: file.name, size: file.size, mime: file.type });

    const dc = conn.dataChannel;
    const chunkSize = negotiateChunkSize(conn);
    const readAt = (start) => file.slice(start, Math.min(start + chunkSize, file.size)).arrayBuffer();

    let offset = 0;
    // Bir sonraki parçayı, mevcut parça gönderilirken önden oku (pipeline) -
    // disk okuması ile ağ gönderimi üst üste biner, ikisi sırayla beklenmez.
    let pending = offset < file.size ? readAt(offset) : null;

    while (pending) {
      const buf = await pending;
      const next = offset + buf.byteLength;
      pending = next < file.size ? readAt(next) : null;

      const wait = bufferFullPromise(dc);
      if (wait) await wait;
      conn.send(buf);

      offset = next;
      onProgress(offset);
    }

    sendControl(conn, { type: 'file-end', id: item.id });
  }

  // --- Gönderen taraf ----------------------------------------------------

  function initSender() {
    const peerId = `lazershare-${randomCode(6)}`;
    const peer = new Peer(peerId);
    let selected = [];

    peer.on('error', (err) => safeShowError(`Bağlantı kurulamadı: ${err.type || err.message}`));

    peer.on('open', () => {
      show('pick');
    });

    const fileInput = document.getElementById('fileInput');
    const pickList = document.getElementById('pickList');
    const startBtn = document.getElementById('startSendBtn');
    const pickerLabel = document.getElementById('pickerLabel');

    fileInput.addEventListener('change', () => {
      selected = Array.from(fileInput.files);
      pickerLabel.textContent = selected.length ? `${selected.length} dosya seçildi` : 'Dosya seç';
      pickList.innerHTML = '';
      for (const f of selected) {
        const li = document.createElement('li');
        li.innerHTML = `<span class="fname">${f.name}</span><span class="fsize">${formatBytes(f.size)}</span>`;
        pickList.appendChild(li);
      }
      startBtn.disabled = selected.length === 0;
    });

    startBtn.addEventListener('click', () => {
      const items = selected.map((file, i) => ({ id: `f${i}_${Date.now()}`, file }));
      // show + waitForReceiver çalışmalı, QR görselinin oluşup oluşmaması bunu etkilememeli.
      show('qr');
      renderQr(peerId);
      waitForReceiver(peer, items);
    });
  }

  function renderQr(peerId) {
    const url = `${location.origin}${location.pathname}?session=${peerId}`;
    document.getElementById('linkText').value = url;
    const qrBox = document.getElementById('qrCanvas');
    qrBox.innerHTML = '';
    try {
      new QRCode(qrBox, { text: url, width: 220, height: 220 });
    } catch (e) {
      qrBox.innerHTML = '<p class="hint">QR kod yüklenemedi (internet?). Linki kopyalayıp diğer telefona gönderin.</p>';
    }
  }

  function waitForReceiver(peer, items) {
    peer.on('connection', (conn) => {
      document.getElementById('qrStatus').textContent = 'Bağlanıyor…';
      conn.on('open', () => {
        sendControl(conn, {
          type: 'offer',
          sender: 'Bir telefon',
          files: items.map(({ id, file }) => ({ id, name: file.name, size: file.size, mime: file.type })),
        });
      });

      conn.on('data', (raw) => {
        const msg = parseControl(raw);
        if (!msg) return;
        if (msg.type === 'accept') {
          runSend(conn, items);
        } else if (msg.type === 'reject') {
          show('rejected');
        } else if (msg.type === 'all-received') {
          document.getElementById('doneMsg').textContent = 'Karşı telefon tüm dosyaları aldı.';
          show('done');
        }
      });

      conn.on('close', () => safeShowError('Bağlantı koptu.'));
      conn.on('error', () => safeShowError('Bağlantı hatası oluştu.'));
    });
  }

  async function runSend(conn, items) {
    show('transfer');
    document.getElementById('transferTitle').textContent = 'Gönderiliyor…';
    const total = items.reduce((s, it) => s + it.file.size, 0) || 1;
    let sentBefore = 0;
    const label = document.getElementById('transferLabel');

    for (const item of items) {
      label.textContent = item.file.name;
      await sendFile(conn, item, (loaded) => {
        scheduleProgress((sentBefore + loaded) / total);
      });
      sentBefore += item.file.size;
    }
    label.textContent = 'Karşı tarafın onaylaması bekleniyor…';
  }

  // --- Alıcı taraf ---------------------------------------------------------

  function initReceiver(sessionId) {
    const peer = new Peer();
    peer.on('error', (err) => safeShowError(`Bağlantı kurulamadı: ${err.type || err.message}`));

    peer.on('open', () => {
      // serialization 'raw': BinaryPack kodlaması ve PeerJS'in 16 KB'lık iç
      // parçalaması devre dışı kalır. Bağlantıyı kuran taraf seçtiği için karşı
      // taraf (gönderen) da otomatik aynı moda geçer.
      const conn = peer.connect(sessionId, { reliable: true, serialization: 'raw' });
      setupReceiverConnection(conn);
    });
  }

  function setupReceiverConnection(conn) {
    let offerFiles = [];
    let currentFile = null;
    let receivedCount = 0;
    let totalBytes = 0;
    let receivedBytesBefore = 0;
    const receivedFiles = [];

    conn.on('open', () => {
      // offer mesajı bekleniyor
    });

    conn.on('data', (raw) => {
      // Kontrol mesajları JSON string, dosya parçaları ikili (ArrayBuffer) gelir.
      const msg = parseControl(raw);
      if (!msg) {
        if (!currentFile) return;
        currentFile.chunks.push(raw);
        const len = raw.byteLength !== undefined ? raw.byteLength : (raw.size || 0);
        currentFile.received += len;
        currentFile.pendingBytes += len;
        // Biriken parçaları periyodik olarak tek bir Blob'a indir: tarayıcı Blob'u
        // gerektiğinde diske taşıyabiliyor, böylece büyük videolarda RAM'de binlerce
        // ArrayBuffer tutulmuyor (telefonda sekmenin çökme sebebi buydu).
        if (currentFile.pendingBytes >= BLOB_FLUSH_BYTES) {
          currentFile.blobParts.push(new Blob(currentFile.chunks));
          currentFile.chunks.length = 0;
          currentFile.pendingBytes = 0;
        }
        // İlerleme çubuğunu her parçada değil, ekran tazelemesi başına bir kez
        // güncelle - parça başına DOM yazımı telefonda ciddi yavaşlama yapıyordu.
        scheduleProgress((receivedBytesBefore + currentFile.received) / totalBytes);
        return;
      }

      switch (msg.type) {
        case 'offer':
          offerFiles = msg.files;
          totalBytes = offerFiles.reduce((s, f) => s + (f.size || 0), 0) || 1;
          renderOffer(msg.sender, offerFiles);
          show('offer');
          break;

        case 'file-start':
          currentFile = {
            id: msg.id, name: msg.name, mime: msg.mime, size: msg.size,
            chunks: [], blobParts: [], pendingBytes: 0, received: 0,
          };
          document.getElementById('transferLabel').textContent = msg.name;
          break;

        case 'file-end':
          if (currentFile) {
            // iOS Safari (ve çoğu tarayıcı) art arda otomatik tetiklenen indirmelerin
            // sadece ilkine izin veriyor - dosyaları burada biriktirip aktarım
            // bitince her biri için ayrı, kullanıcının dokunacağı bir "İndir"
            // bağlantısı gösteriyoruz (her tıklama kendi kullanıcı etkileşimi sayılır).
            const blob = new Blob([...currentFile.blobParts, ...currentFile.chunks], { type: currentFile.mime || 'application/octet-stream' });
            // Kalite/bütünlük kontrolü: alınan bayt sayısı, gönderenin bildirdiği
            // orijinal dosya boyutuyla birebir eşleşmeli (kayıpsız aktarım varsayımı).
            const mismatch = blob.size !== currentFile.size;
            receivedFiles.push({ name: currentFile.name, blob, mismatch });
            receivedBytesBefore += currentFile.size;
            receivedCount++;
          }
          currentFile = null;
          if (receivedCount >= offerFiles.length) {
            document.getElementById('progressFill').style.width = '100%';
            sendControl(conn, { type: 'all-received' });
            const mismatches = receivedFiles.filter((f) => f.mismatch);
            document.getElementById('doneMsg').textContent = mismatches.length
              ? `${receivedFiles.length} dosya alındı. ⚠ ${mismatches.length} dosyada boyut uyuşmazlığı var (aşağıda işaretli) - o dosyaları yeniden göndermeyi deneyin.`
              : `${receivedFiles.length} dosya alındı, boyutlar orijinaliyle eşleşiyor. Önizlemek için dokun, kaydetmek için lightbox'taki "Kaydet"i kullan.`;
            renderGallery(receivedFiles);
            show('done');
          }
          break;
      }
    });

    document.getElementById('acceptBtn').addEventListener('click', () => {
      sendControl(conn, { type: 'accept' });
      show('transfer');
      document.getElementById('transferTitle').textContent = 'Alınıyor…';
    });

    document.getElementById('rejectBtn').addEventListener('click', () => {
      sendControl(conn, { type: 'reject' });
      show('rejected');
    });

    conn.on('close', () => safeShowError('Bağlantı koptu.'));
    conn.on('error', () => safeShowError('Bağlantı hatası oluştu.'));
  }

  function renderOffer(sender, files) {
    document.getElementById('senderName').textContent = sender;
    const totalBytes = files.reduce((sum, f) => sum + (f.size || 0), 0);
    const photoCount = files.filter((f) => !(f.mime || '').startsWith('video/')).length;
    const videoCount = files.filter((f) => (f.mime || '').startsWith('video/')).length;
    const parts = [];
    if (photoCount) parts.push(`${photoCount} fotoğraf`);
    if (videoCount) parts.push(`${videoCount} video`);
    document.getElementById('offerSummary').textContent = `${parts.join(', ')} · ${formatBytes(totalBytes)}`;

    const list = document.getElementById('offerList');
    list.innerHTML = '';
    for (const f of files) {
      const li = document.createElement('li');
      li.innerHTML = `<span class="fname">${f.name}</span><span class="fsize">${formatBytes(f.size)}</span>`;
      list.appendChild(li);
    }
  }

  function renderGallery(files) {
    const grid = document.getElementById('galleryGrid');
    grid.innerHTML = '';
    for (const f of files) {
      const url = URL.createObjectURL(f.blob);
      const isVideo = (f.blob.type || '').startsWith('video/');
      const thumb = document.createElement('div');
      thumb.className = 'thumb';
      if (isVideo) {
        const video = document.createElement('video');
        video.src = url;
        video.muted = true;
        video.playsInline = true;
        thumb.appendChild(video);
        const badge = document.createElement('div');
        badge.className = 'play-badge';
        badge.textContent = '▶';
        thumb.appendChild(badge);
      } else {
        const img = document.createElement('img');
        img.src = url;
        thumb.appendChild(img);
      }
      if (f.mismatch) {
        const warn = document.createElement('div');
        warn.className = 'mismatch-badge';
        warn.textContent = '⚠';
        warn.title = 'Boyut uyuşmazlığı - dosya eksik/bozuk olabilir';
        thumb.appendChild(warn);
      }
      // Dokununca sayfadan HİÇ ayrılmadan (navigasyon yok) lightbox içinde açılır -
      // bir önceki sürümde <a download> tıklaması sayfayı foto/video ile
      // değiştiriyor, bu da WebRTC bağlantısını ve JS durumunu öldürüyordu.
      thumb.addEventListener('click', () => openLightbox(url, f.name, isVideo));
      grid.appendChild(thumb);
    }

    const shareBtn = document.getElementById('shareAllBtn');
    const filesForShare = files.map((f) => new File([f.blob], f.name, { type: f.blob.type }));
    if (navigator.canShare && navigator.canShare({ files: filesForShare })) {
      shareBtn.classList.remove('hidden');
      shareBtn.onclick = () => {
        navigator.share({ files: filesForShare }).catch(() => {});
      };
    } else {
      shareBtn.classList.add('hidden');
    }
  }

  function openLightbox(url, name, isVideo) {
    const content = document.getElementById('lightboxContent');
    content.innerHTML = '';
    if (isVideo) {
      const video = document.createElement('video');
      video.src = url;
      video.controls = true;
      video.autoplay = true;
      video.playsInline = true;
      content.appendChild(video);
    } else {
      const img = document.createElement('img');
      img.src = url;
      content.appendChild(img);
    }
    const saveLink = document.getElementById('lightboxSave');
    saveLink.href = url;
    saveLink.download = name;
    document.getElementById('lightbox').classList.remove('hidden');
  }

  document.getElementById('lightboxClose').addEventListener('click', () => {
    const video = document.querySelector('#lightboxContent video');
    if (video) video.pause();
    document.getElementById('lightbox').classList.add('hidden');
    document.getElementById('lightboxContent').innerHTML = '';
  });

  // --- Giriş noktası ---------------------------------------------------------

  document.getElementById('restartBtn').addEventListener('click', () => location.reload());
  document.getElementById('restartBtnR').addEventListener('click', () => location.reload());

  const sessionId = new URLSearchParams(location.search).get('session');
  if (sessionId) {
    show('init');
    initReceiver(sessionId);
  } else {
    show('init');
    initSender();
  }
})();
