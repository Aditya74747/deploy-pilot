FROM python:3.13.18-slim

WORKDIR /app
# Dependencies first: this layer stays cached as long as requirements.txt does not change
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

# Run as a normal user, not as root
RUN useradd --uid 1000 app
USER app

ENV PYTHONUNBUFFERED=1
CMD ["python", "main.py"]
