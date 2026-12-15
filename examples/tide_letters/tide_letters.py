"""《退潮来信》网页客户端。请在另一个终端单独运行 python -m examples.tide_letters.tide_backend。"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PAGE = Path(__file__).with_name("index.html")


class PageHandler(BaseHTTPRequestHandler):
    # 只提供聊天页，避免把同目录的世界观密档和角色原稿公开给浏览器。
    def do_GET(self):
        if self.path.split("?", 1)[0] not in ("/", "/index.html"):
            self.send_error(404)
            return
        body = PAGE.read_bytes().replace(b"__BACKEND_PORT__", str(self.server.backend_port).encode())
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8020)
    parser.add_argument("--backend-port", type=int, default=8000)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), PageHandler) as server:
        server.backend_port = args.backend_port
        print(f"网页 http://127.0.0.1:{args.port}/  |  需单独启动后端 http://127.0.0.1:{args.backend_port}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
