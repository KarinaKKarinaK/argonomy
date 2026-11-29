"""Check the Gemini API connection.

Run from loops/:  uv run --project rua_eval --with python-dotenv python test_api.py
"""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai

load_dotenv(Path(__file__).with_name(".env"))

key = os.environ.get("GEMINI_API_KEY", "").strip()
if not key:
    sys.exit("GEMINI_API_KEY is empty: paste your key into .env first.")

client = genai.Client(api_key=key)

models = [
    m.name.removeprefix("models/")
    for m in client.models.list()
    if "generateContent" in (m.supported_actions or [])
]
print(f"Key works. {len(models)} models available:")
for name in models:
    print("  ", name)

model = os.environ.get("GEMINI_MODEL") or "gemini-3.8-flash"
print(f"\nTesting generate_content with {model} ...")
response = client.models.generate_content(
    model=model, contents="Say hello to the hackathon in one short sentence."
)
print(response.text)
