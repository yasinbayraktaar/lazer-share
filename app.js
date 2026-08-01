(() => {
  const SEND_CHUNK_SIZE = 64 * 1024; // 64 KB - DataChannel'a tek seferde gönderilen mesaj boyutu
  const READ_BATCH_SIZE = 1024 * 1024; // 1 MB - Blob'dan tek "await" ile okunan parça (küçük chunk'larda her biri ayrı await=çok yavaş)
  const BUFFER_HIGH = 1024 * 1024; // bu değeri aşınca gönderim duraklar (backpressure)
  const BUFFER_LOW = 512 * 1024; // buna düşünce gönderime devam edilir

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

  function waitForBufferLow(dataChannel) {
    return new Promise((resolve) => {
      if (!dataChannel || dataChannel.bufferedAmount < BUFFER_HIGH) return resolve();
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
    conn.send({ type: 'file-start', id: item.id, name: file.name, size: file.size, mime: file.type });
    let offset = 0;
    while (offset < file.size) {
      // Diskten/Blob'dan 1 MB'lık bir bloğu TEK "await" ile oku (küçük parçalarda
      // her biri ayrı await gerektiriyordu - asıl yavaşlığın kaynağı buydu, ağ değil).
      const batchEnd = Math.min(offset + READ_BATCH_SIZE, file.size);
      const batchBuf = await file.slice(offset, batchEnd).arrayBuffer();

      // O 1 MB'lık bloğu DataChannel'a güvenli 64 KB'lık parçalar halinde, senkron
      // olarak (ekstra await olmadan) gönder - sadece backpressure doluysa bekle.
      let batchOffset = 0;
      while (batchOffset < batchBuf.byteLength) {
        const chunkEnd = Math.min(batchOffset + SEND_CHUNK_SIZE, batchBuf.byteLength);
        const chunk = batchBuf.slice(batchOffset, chunkEnd);
        await waitForBufferLow(conn.dataChannel);
        conn.send(chunk);
        batchOffset = chunkEnd;
      }

      offset = batchEnd;
      onProgress(offset);
    }
    conn.send({ type: 'file-end', id: item.id });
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
        conn.send({
          type: 'offer',
          sender: 'Bir telefon',
          files: items.map(({ id, file }) => ({ id, name: file.name, size: file.size, mime: file.type })),
        });
      });

      conn.on('data', (msg) => {
        if (!msg || typeof msg !== 'object') return;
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
    const fill = document.getElementById('progressFill');
    const label = document.getElementById('transferLabel');

    for (const item of items) {
      label.textContent = item.file.name;
      await sendFile(conn, item, (loaded) => {
        fill.style.width = `${Math.min(100, ((sentBefore + loaded) / total) * 100)}%`;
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
      const conn = peer.connect(sessionId, { reliable: true });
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

    conn.on('data', (msg) => {
      // PeerJS binary chunk'ları ortama göre ArrayBuffer, TypedArray (Uint8Array) ya
      // da Blob olarak teslim edebilir - hepsini ikili parça say, yoksa sessizce
      // düşer ve dosya eksik/bozuk iner.
      const isBinaryChunk = msg instanceof ArrayBuffer || ArrayBuffer.isView(msg) || (typeof Blob !== 'undefined' && msg instanceof Blob);
      if (isBinaryChunk) {
        if (!currentFile) return;
        currentFile.chunks.push(msg);
        const len = msg.byteLength !== undefined ? msg.byteLength : msg.size;
        currentFile.received += len;
        const fill = document.getElementById('progressFill');
        const overall = receivedBytesBefore + currentFile.received;
        fill.style.width = `${Math.min(100, (overall / totalBytes) * 100)}%`;
        return;
      }
      if (!msg || typeof msg !== 'object') return;

      switch (msg.type) {
        case 'offer':
          offerFiles = msg.files;
          totalBytes = offerFiles.reduce((s, f) => s + (f.size || 0), 0) || 1;
          renderOffer(msg.sender, offerFiles);
          show('offer');
          break;

        case 'file-start':
          currentFile = { id: msg.id, name: msg.name, mime: msg.mime, size: msg.size, chunks: [], received: 0 };
          document.getElementById('transferLabel').textContent = msg.name;
          break;

        case 'file-end':
          if (currentFile) {
            // iOS Safari (ve çoğu tarayıcı) art arda otomatik tetiklenen indirmelerin
            // sadece ilkine izin veriyor - dosyaları burada biriktirip aktarım
            // bitince her biri için ayrı, kullanıcının dokunacağı bir "İndir"
            // bağlantısı gösteriyoruz (her tıklama kendi kullanıcı etkileşimi sayılır).
            const blob = new Blob(currentFile.chunks, { type: currentFile.mime || 'application/octet-stream' });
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
            conn.send({ type: 'all-received' });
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
      conn.send({ type: 'accept' });
      show('transfer');
      document.getElementById('transferTitle').textContent = 'Alınıyor…';
    });

    document.getElementById('rejectBtn').addEventListener('click', () => {
      conn.send({ type: 'reject' });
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
