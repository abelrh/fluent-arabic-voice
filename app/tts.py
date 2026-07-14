# app/tts.py
import asyncio
import edge_tts
import os
import re
import threading

# سرعة أبطأ شوية عن افتراضي edge-tts (+0%) عشان النطق يبقى أوضح
# ومفهوم أكتر، خصوصًا في الجمل الطويلة أو اللي فيها كلمات عامية.
# جرب "-18%" لو لسه حاسس إنه سريع.
RATE = "-10%"
PITCH = "+0Hz"


def clean_text_for_tts(text: str) -> str:
    """تنظيف النص من رموز الماركداون والنجوم الزائدة لضمان نقاء الصوت."""
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"__(.*?)__", r"\1", text)
    text = re.sub(r"\*(.*?)\*", r"\1", text)
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"^[\-\*•]\s+", "", text, flags=re.MULTILINE)
    text = text.replace("*", "").replace("#", "").replace("`", "")
    # تكرار علامات الترقيم (!!! أو ؟؟؟) بيتحول لعلامة واحدة، لأن التكرار
    # بيخلي محرك النطق يعمل وقفة أو تنغيم غريب مش مفهوم
    text = re.sub(r"([!؟?.,،])\1+", r"\1", text)
    lines = [line.strip() for line in text.splitlines()]
    lines = [line for line in lines if line]
    text = " ".join(lines)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip()


def split_text_into_chunks(text: str, max_chars: int = 2000) -> list:
    """تقسيم النص الطويل جداً إلى أجزاء صغيرة بناءً على الفواصل والنقاط."""
    sentences = re.split(r"(?<=[.،؟?])\s+", text)
    chunks = []
    current_chunk = ""
    for sentence in sentences:
        if len(current_chunk) + len(sentence) + 1 < max_chars:
            current_chunk += (" " if current_chunk else "") + sentence
        else:
            if current_chunk:
                chunks.append(current_chunk)
            current_chunk = sentence
    if current_chunk:
        chunks.append(current_chunk)
    return chunks


async def _execute_tts_task(text_chunks: list, voice: str, output_audio_path: str):
    """دالة فرعية غير متزامنة (Async) تقوم بالتوليد والدمج الفعلي."""
    temp_files = []
    try:
        for i, chunk in enumerate(text_chunks):
            temp_path = f"temp_part_{i}.mp3"
            communicate = edge_tts.Communicate(chunk, voice, rate=RATE, pitch=PITCH)
            await communicate.save(temp_path)
            temp_files.append(temp_path)

        with open(output_audio_path, "wb") as outfile:
            for temp_file in temp_files:
                if os.path.exists(temp_file):
                    with open(temp_file, "rb") as infile:
                        outfile.write(infile.read())
                    os.remove(temp_file)
    except Exception as e:
        for temp_file in temp_files:
            if os.path.exists(temp_file):
                os.remove(temp_file)
        raise e


def _run_in_new_loop(text_chunks: list, voice: str, output_audio_path: str, result_holder: dict):
    """
    بتشتغل جوه Thread منفصل تماماً، فبتقدر تستخدم asyncio.run() بأمان
    لأنه هيعمل loop جديد نظيف من غير أي تعارض مع loop الـ Streamlit الأساسي.
    """
    try:
        asyncio.run(_execute_tts_task(text_chunks, voice, output_audio_path))
    except Exception as e:
        result_holder["error"] = e


def text_to_speech_arabic(text: str, output_audio_path: str = "summary_voice.mp3") -> str:
    """التحويل الآمن للنصوص الطويلة إلى صوت، بدون تعارض مع event loop بتاع Streamlit."""
    cleaned_text = clean_text_for_tts(text)
    voice = "ar-EG-ShakirNeural"
    text_chunks = split_text_into_chunks(cleaned_text, max_chars=2000)

    result_holder = {}
    thread = threading.Thread(
        target=_run_in_new_loop,
        args=(text_chunks, voice, output_audio_path, result_holder),
    )
    thread.start()
    thread.join()

    if "error" in result_holder:
        raise result_holder["error"]

    return output_audio_path