"""One local model at a time; Ollama and OpenAI-compatible llama.cpp servers."""
import http.client
import json
import platform
import socket
import threading
import time
import urllib.parse
import psutil

def hardware():
    ram = psutil.virtual_memory().total / 1024**3
    return {'os': platform.system(), 'architecture': platform.machine(),
            'ram_gb': round(ram, 2), 'cpus': psutil.cpu_count(),
            'model': 'qwen2.5-coder:1.5b' if ram < 12 else 'qwen2.5-coder:3b',
            'context': 8192 if ram >= 7 else 4096, 'threads': max(1, (psutil.cpu_count() or 2)-2)}

class LocalModel:
    def __init__(self, config):
        self.config = config
        endpoint = urllib.parse.urlsplit(config['endpoint'])
        if endpoint.scheme != 'http' or endpoint.hostname not in ('localhost', '127.0.0.1', '::1'):
            raise ValueError('Inference endpoint must be local HTTP on loopback')
        self.host, self.port = endpoint.hostname, endpoint.port or 80
        self.connection = None
        self.lock = threading.Lock()
        self.cancelled = threading.Event()

    def cancel(self):
        self.cancelled.set()
        with self.lock:
            if self.connection:
                try:
                    if self.connection.sock:
                        self.connection.sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                self.connection.close()

    def request(self, path, payload=None, timeout=300):
        if self.cancelled.is_set():
            raise InterruptedError('Model request stopped')
        connection = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        with self.lock:
            self.connection = connection
        try:
            connection.request('GET' if payload is None else 'POST', path,
                               body=None if payload is None else json.dumps(payload),
                               headers={'Content-Type': 'application/json'})
            response = connection.getresponse()
            data = response.read(4*1024*1024+1)
            if len(data) > 4*1024*1024:
                raise ValueError('Inference response exceeded size limit')
            if response.status != 200:
                raise ConnectionError(f'Local inference HTTP {response.status}: {data[:300]!r}')
            return json.loads(data)
        finally:
            connection.close()
            with self.lock:
                self.connection = None

    def initialize(self):
        if self.config['backend'] == 'ollama':
            tags = self.request('/api/tags', timeout=10)
            names = [item['name'] for item in tags.get('models', [])]
            if self.config['model'] not in names:
                raise RuntimeError(f"Model {self.config['model']} is not installed. Run: ollama pull {self.config['model']}")
        else:
            self.request('/v1/models', timeout=10)

    def generate(self, prompt):
        started = time.perf_counter()
        if self.config['backend'] == 'ollama':
            answer = self.request('/api/generate', {
                'model': self.config['model'], 'prompt': prompt, 'stream': False, 'format': 'json',
                'keep_alive': '5m', 'options': {'num_ctx': self.config['context'],
                    'num_predict': self.config.get('max_tokens', 6000), 'temperature': .3,
                    'num_thread': self.config['threads']}})
            content = answer['response']
        else:
            answer = self.request('/v1/chat/completions', {
                'model': self.config['model'], 'messages': [{'role': 'user', 'content': prompt}],
                'temperature': .3, 'max_tokens': self.config.get('max_tokens', 6000),
                'response_format': {'type': 'json_object'}})
            content = answer['choices'][0]['message']['content']
        if content.strip().startswith('```'):
            content = content.strip().split('\n', 1)[1].rsplit('```', 1)[0]
        return json.loads(content), {'seconds': time.perf_counter()-started,
                                    'model': self.config['model'], 'backend': self.config['backend']}
