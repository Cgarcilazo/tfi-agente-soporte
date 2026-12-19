FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src:/app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY pyproject.toml ./
COPY src/ src/
COPY skills/ skills/
COPY data/mock/ data/mock/
COPY ui/ ui/
COPY .streamlit/ .streamlit/
COPY evals/ evals/
COPY tests/ tests/

RUN mkdir -p /app/data/runtime
EXPOSE 8000 8501 8765
CMD ["uvicorn", "soporte_agent.api:app", "--host", "0.0.0.0", "--port", "8000"]
