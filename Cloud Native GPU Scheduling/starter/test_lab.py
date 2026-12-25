"""临时监听随机本机端口，测试后自动关闭。"""
import json
import unittest
from http.client import HTTPConnection
from threading import Thread

from model import fit, predict
from server import Handler, ThreadingHTTPServer


class LabTest(unittest.TestCase):
    def test_training(self):
        self.assertEqual(fit([(1, 4), (2, 7), (3, 10)]), (3, 1))
        self.assertEqual(predict(5), 11)

    def test_api(self):
        cases = [
            ("/health", 200, {"status": "ready"}),
            ("/predict?batch=5", 200, {"batch": 5, "predicted_ms": 11}),
            ("/predict?batch=1", 200, {"batch": 1, "predicted_ms": 3}),
            ("/predict?batch=32", 200, {"batch": 32, "predicted_ms": 65}),
            ("/predict?batch=0", 400, None),
            ("/predict?batch=33", 400, None),
            ("/predict?batch=two", 400, None),
            ("/predict?batch=1&batch=2", 400, None),
            ("/predict", 400, None),
            ("/missing", 404, None),
        ]
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                for path, status, expected in cases:
                    with self.subTest(path=path):
                        client = HTTPConnection(*server.server_address, timeout=3)
                        try:
                            client.request("GET", path)
                            response = client.getresponse()
                            data = json.loads(response.read())
                            self.assertEqual(response.status, status)
                            if expected is None:
                                self.assertIn("error", data)
                            else:
                                self.assertEqual(data, expected)
                        finally:
                            client.close()
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main(verbosity=2)
