"""
تحويل الصوت اللي المستخدم سجله لنص، باستخدام Groq Whisper (سريع جدًا).
"""

import os
from groq import Groq

_client = None

# تلميح بسيط لـ Whisper إن الكلام عامية مصرية، بيحسّن التعرف على اللهجة
DIALECT_HINT = "الكلام ده صوت شخص بيتكلم عربي مصري عامية في مكالمة عادية."


def get_client():
    global _client
    if _client is None:
        _client = Groq(api_key=os.getenv("GROQ_API_KEY"))
    return _client


def transcribe_audio(file_path: str) -> str:
    """بياخد مسار ملف صوتي ويرجع النص المنطوق فيه."""
    client = get_client()
    with open(file_path, "rb") as f:
        transcription = client.audio.transcriptions.create(
            file=f,
            model="whisper-large-v3-turbo",  # أسرع نسخة، ودقتها كويسة مع العربي
            language="ar",
            prompt=DIALECT_HINT,
            temperature=0.0,
            response_format="text",
        )
    if isinstance(transcription, str):
        return transcription.strip()
    return getattr(transcription, "text", str(transcription)).strip()
