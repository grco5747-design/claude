import os
import requests
from collections import defaultdict, deque
from flask import Flask, request, jsonify
from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()

VERIFY_TOKEN = os.environ["VERIFY_TOKEN"]            # أي كلمة سرية تختارها
WHATSAPP_TOKEN = os.environ["WHATSAPP_TOKEN"]        # من Meta
PHONE_NUMBER_ID = os.environ["PHONE_NUMBER_ID"]      # من Meta
ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]  # من console.anthropic.com

MODEL = "claude-sonnet-5-5"
MAX_HISTORY = 20  # عدد الرسائل المحفوظة لكل مستخدم

SYSTEM_PROMPT = (
    "أنت مساعد ذكي ومهذب على واتساب. جاوب بنفس لغة ولهجة المستخدم، "
    "وخلي ردودك قصيرة وواضحة لأنها تنقرأ على الموبايل."
)

app = Flask(__name__)
client = Anthropic(api_key=ANTHROPIC_API_KEY)

# سجل المحادثات بالذاكرة (يضيع عند إعادة التشغيل، للإنتاج استخدم قاعدة بيانات)
histories = defaultdict(lambda: deque(maxlen=MAX_HISTORY))
seen_messages = deque(maxlen=1000)  # لمنع معالجة نفس الرسالة مرتين

GRAPH_URL = f"https://graph.facebook.com/v21.0/{PHONE_NUMBER_ID}/messages"
HEADERS = {
    "Authorization": f"Bearer {WHATSAPP_TOKEN}",
    "Content-Type": "application/json",
}


def send_whatsapp(to: str, text: str):
    # واتساب يحدد 4096 حرف للرسالة
    for i in range(0, len(text), 4000):
        payload = {
            "messaging_product": "whatsapp",
            "to": to,
            "type": "text",
            "text": {"body": text[i:i + 4000]},
        }
        r = requests.post(GRAPH_URL, headers=HEADERS, json=payload, timeout=30)
        if not r.ok:
            print("WhatsApp send error:", r.status_code, r.text)


def ask_claude(user_id: str, user_text: str) -> str:
    history = histories[user_id]
    history.append({"role": "user", "content": user_text})

    # لازم أول رسالة تكون من المستخدم
    messages = list(history)
    while messages and messages[0]["role"] != "user":
        messages.pop(0)

    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=1000,
            system=SYSTEM_PROMPT,
            messages=messages,
        )
        answer = response.content[0].text
    except Exception as e:
        print("Claude error:", e)
        history.pop()  # نشيل رسالة المستخدم الفاشلة
        return "صار خطأ مؤقت، جرب مرة ثانية بعد شوية."

    history.append({"role": "assistant", "content": answer})
    return answer


@app.get("/webhook")
def verify():
    if (
        request.args.get("hub.mode") == "subscribe"
        and request.args.get("hub.verify_token") == VERIFY_TOKEN
    ):
        return request.args.get("hub.challenge", ""), 200
    return "Forbidden", 403


@app.post("/webhook")
def receive():
    data = request.get_json(silent=True) or {}
    try:
        for entry in data.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                for msg in value.get("messages", []):
                    msg_id = msg.get("id")
                    if msg_id in seen_messages:
                        continue
                    seen_messages.append(msg_id)

                    sender = msg["from"]
                    if msg.get("type") != "text":
                        send_whatsapp(sender, "حالياً أكدر أرد على الرسائل النصية بس.")
                        continue

                    text = msg["text"]["body"]
                    answer = ask_claude(sender, text)
                    send_whatsapp(sender, answer)
    except Exception as e:
        print("Webhook error:", e)

    # لازم نرجع 200 بسرعة حتى Meta ما تعيد الإرسال
    return jsonify(status="ok"), 200


@app.get("/")
def home():
    return "WhatsApp Claude bot is running", 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
