import http.server
import os
import sys

os.chdir(os.path.dirname(os.path.abspath(__file__)))


class NoCacheHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header('Cache-Control', 'no-store, no-cache, must-revalidate')
        self.send_header('Pragma', 'no-cache')
        super().end_headers()


if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8090
    # address_family sınıf niteliğini açıkça AF_INET (IPv4) olarak zorla; bazı
    # ortamlarda boş host ('') dual-stack/IPv6-only'e çözümlenip telefonların
    # IPv4 üzerinden bağlanmasını engelliyordu.
    http.server.ThreadingHTTPServer.address_family = __import__('socket').AF_INET
    server = http.server.ThreadingHTTPServer(('0.0.0.0', port), NoCacheHandler)
    print(f'Serving on 0.0.0.0:{port} (IPv4)')
    server.serve_forever()
