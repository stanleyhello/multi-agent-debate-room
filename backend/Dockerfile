FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py providers.py debate_engine.py evaluation.py answer_format.py question_generator.py forecasting.py forecasting_api.py btf3.py site_session.py ./
COPY db ./db
RUN mkdir -p /app/evaluation_data /app/forecasting_data && chown 65532:65532 /app/evaluation_data /app/forecasting_data
USER 65532:65532
ENV PORT=8080
ENV EVALUATION_DATA_DIR=/app/evaluation_data HF_HOME=/tmp/huggingface
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port \"${PORT}\""]
