import urllib.request
import json

API = "http://localhost:8000"

# 1. Health check
r = urllib.request.urlopen(f"{API}/health")
data = json.loads(r.read())
print("Health:", data)

# 2. Upload a PDF using multipart
import http.client

pdf_path = r"C:\xampp\htdocs\dashboard\docs\auto-start-xampp.pdf"
boundary = "----PyBoundary123"

with open(pdf_path, "rb") as f:
    file_content = f.read()

header = (
    f"--{boundary}\r\n"
    f'Content-Disposition: form-data; name="file"; filename="auto-start-xampp.pdf"\r\n'
    f"Content-Type: application/pdf\r\n\r\n"
).encode()

footer = f"\r\n--{boundary}--\r\n".encode()
body = header + file_content + footer

req = urllib.request.Request(f"{API}/upload", data=body, method="POST")
req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
r = urllib.request.urlopen(req)
upload = json.loads(r.read())
print("Upload:", upload)

# 3. Chat
payload = json.dumps({"question": "What is XAMPP auto-start about?"}).encode()
req = urllib.request.Request(f"{API}/chat", data=payload, method="POST")
req.add_header("Content-Type", "application/json")
r = urllib.request.urlopen(req)
chat_resp = json.loads(r.read())
print("Answer:", chat_resp["answer"][:300])
print("Sources:", chat_resp["sources"])
