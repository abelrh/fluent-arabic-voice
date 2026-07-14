# Dockerfile مخصص لتشغيل المشروع على Hugging Face Spaces (Docker SDK).
# Spaces بتشغّل الكونتينر وتوجّه الترافيك العام على البورت المحدد في
# README.md (app_port: 7860)، فلازم السيرفر جوه يستمع على نفس البورت.

FROM python:3.11-slim

# ffmpeg مطلوبة كتبعية شائعة لمكتبات معالجة الصوت (زي بعض إصدارات
# edge-tts/groq عند التعامل مع صيغ صوت معينة). لو مش محتاجها فعليًا
# ممكن تشيلها بعدين لتقليل حجم الصورة.
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# يوزر غير root بمعرّف 1000: ده شرط أساسي عشان "Dev Mode" بتاع
# Hugging Face يشتغل صح، وممارسة أمان سليمة بشكل عام.
RUN useradd -m -u 1000 user
USER user
ENV PATH="/home/user/.local/bin:$PATH"

WORKDIR /app

# بننسخ requirements.txt لوحده الأول عشان طبقة الـ pip install تتخزن
# (cache) ومتتكررش كل مرة إلا لو requirements.txt نفسه اتغيّر.
COPY --chown=user ./requirements.txt requirements.txt
RUN pip install --no-cache-dir --upgrade -r requirements.txt

# باقي كود المشروع (مجلد app/ بالكامل: main.py, agent.py, stt.py,
# tts.py, static/...)
COPY --chown=user . /app

EXPOSE 7860

# --host 0.0.0.0 ضروري عشان الكونتينر يستقبل ترافيك من برّاه، مش بس
# من جوه نفسه.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "7860"]