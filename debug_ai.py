import os
import json
import re
import google.generativeai as genai
import openai
from dotenv import load_dotenv

load_dotenv()
GOOGLE_KEY = os.getenv('GOOGLE_API_KEY')
OPENAI_KEY = os.getenv('OPENAI_API_KEY')

print(f"🔑 GOOGLE_API_KEY: {GOOGLE_KEY[:5]}...")

# 1. Test Gemini with Search + Plain Text (No JSON Mode)
print("\n🧪 Testing Gemini (Search + Regex Parsing)...")
try:
    genai.configure(api_key=GOOGLE_KEY)
    model = genai.GenerativeModel('gemini-2.0-flash')
    
    prompt = """한국 주식 '삼성전자'의 최신 뉴스를 검색하고 투자 의견을 JSON으로 주세요.
    반드시 다음 포맷을 지키세요: {"action": "BUY/HOLD/SELL", "reason": "이유"}"""
    
    print("   Sending request...")
    # NO generation_config={'response_mime_type': 'application/json'} here!
    response = model.generate_content(
        prompt
    )
    print(f"✅ Gemini Raw Response:\n{response.text[:200]}...")
    
    # Regex Extraction
    match = re.search(r'\{.*\}', response.text, re.DOTALL)
    if match:
        print(f"✅ Parsed JSON: {json.loads(match.group(0))}")
    else:
        print("❌ Could not extract JSON")
    
except Exception as e:
    print(f"❌ Gemini Error: {e}")

# 2. Test OpenAI JSON (Confirming it still works)
print("\n🧪 Testing OpenAI (JSON Mode)...")
try:
    client = openai.OpenAI(api_key=OPENAI_KEY)
    resp = client.chat.completions.create(
        model="gpt-4o",
        messages=[{"role": "user", "content": "Return JSON: {\"status\": \"ok\"}"}],
        response_format={"type": "json_object"}
    )
    print(f"✅ OpenAI Response: {resp.choices[0].message.content}")
except Exception as e:
    print(f"❌ OpenAI Error: {e}")
