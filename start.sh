#!/bin/bash

# Start script for hosting platforms (Render, Heroku, etc.)

echo "🚀 Starting Legacy Code Challenge..."

# Install dependencies if needed
if [ ! -d "venv" ]; then
    echo "📦 Installing dependencies..."
    pip install -r requirements.txt
fi

# Launch the authenticated API and built frontend
exec uvicorn backend.app:app --host 0.0.0.0 --port "${PORT:-7860}"
