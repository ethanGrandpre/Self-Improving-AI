"""HTTP wire contract tests against a fake server; not model-capability evidence."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import unittest
from protected.inference import LocalModel

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, payload):
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.answer({'models': [{'name': 'fixture'}]} if self.path == '/api/tags' else {'data': []})

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.last_request = request
        if self.path == '/api/generate':
            self.answer({'response': '{"objective": "wire protocol test"}'})
        else:
            self.answer({'choices': [{'message': {'content': '{"objective": "wire protocol test"}'}}]})

class InferenceTests(unittest.TestCase):
    def test_both_local_backend_protocols(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for backend in ['ollama', 'llama.cpp']:
                model = LocalModel({'endpoint': f'http://127.0.0.1:{server.server_port}',
                    'backend': backend, 'model': 'fixture', 'context': 4096, 'threads': 2})
                model.initialize()
                result, metrics = model.generate('Test the JSON protocol')
                self.assertEqual(result['objective'], 'wire protocol test')
                self.assertGreater(metrics['seconds'], 0)
                self.assertEqual(server.last_request['model'], 'fixture')
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

if __name__ == '__main__':
    unittest.main()
