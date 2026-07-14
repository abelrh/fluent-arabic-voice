import os
import uuid
import shutil
import tempfile
import base64
import asyncio

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.stt import transcribe_audio
from app.tts import text_to_speech_arabic
from app.agent import ask_agent

app = FastAPI(title="المساعد الصوتي")

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
TMP_DIR = os.path.join(tempfile.gettempdir(), "voice_agent")
os.makedirs(TMP_DIR, exist_ok=True)


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/health")
def health():
    """للتأكد إن السيرفر ومفاتيح الـ API متظبطة صح."""
    return {
        "server": "ok",
        "google_api_key_set": bool(os.getenv("GOOGLE_API_KEY")),
        "groq_api_key_set": bool(os.getenv("GROQ_API_KEY")),
        "gemini_model": os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
    }


@app.post("/api/chat")
async def chat(audio: UploadFile = File(...)):
    """
    بتستقبل مقطع صوتي من المتصفح، وترجع:
    - user_text: النص اللي المستخدم قاله
    - reply_text: رد الـ agent
    - audio_base64: صوت الرد بصوت بنت، مُرمّز base64
    """
    session_id = uuid.uuid4().hex
    input_path = os.path.join(TMP_DIR, f"{session_id}_in.webm")
    output_path = os.path.join(TMP_DIR, f"{session_id}_out.mp3")

    try:
        with open(input_path, "wb") as f:
            shutil.copyfileobj(audio.file, f)

        try:
            user_text = transcribe_audio(input_path)
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"مشكلة في تحويل الصوت لنص: {e}")

        if not user_text:
            raise HTTPException(status_code=400, detail="مقدرتش أسمع أي كلام واضح، جرب تاني.")

        try:
            reply_text = ask_agent(user_text)
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"مشكلة في الرد من الموديل: {e}")

        try:
            # text_to_speech_arabic دالة عادية (مش async) وبتفتح Thread
            # جواها، فبنشغّلها هنا عن طريق asyncio.to_thread عشان متقفلش
            # (تبلوك) السيرفر كله وهي شغالة.
            await asyncio.to_thread(text_to_speech_arabic, reply_text, output_path)
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"مشكلة في تحويل النص لصوت: {e}")

        with open(output_path, "rb") as f:
            audio_b64 = base64.b64encode(f.read()).decode("utf-8")

        return JSONResponse({
            "user_text": user_text,
            "reply_text": reply_text,
            "audio_base64": audio_b64,
        })

    finally:
        for p in (input_path, output_path):
            if os.path.exists(p):
                os.remove(p)


# لازم يتحط بعد تعريف الـ routes عشان ميغطيش /api/chat أو /health
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
