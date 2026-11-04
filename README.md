---
title: Legacy Code Challenge
emoji: 🐛
colorFrom: red
colorTo: pink
sdk: gradio
python_version: 3.11
app_file: app.py
pinned: false
hf_oauth: true
---

# 🐛 Legacy Code Challenge

AI-powered educational tool for debugging legacy code. Students receive buggy code from real GitHub repositories and must fix it with AI assistance.

## Features
- 🔍 Automated bug injection into real codebases
- 🤖 AI-powered hint system (GPT-4o)
- 🧪 Automated testing and scoring
- 📊 Optional Google Sheets summaries
- 💾 Complete submission storage in Supabase

## How to Use
1. Enter your OpenAI API key
2. Choose a GitHub repository (or use default: mahmoud/boltons)
3. Select difficulty level
4. Debug the injected bugs!

## Submission Storage
Create a free Supabase project and configure `SUPABASE_URL` and `SUPABASE_SECRET_KEY` in Hugging Face Spaces Settings. Follow [SUPABASE_SETUP.md](SUPABASE_SETUP.md) for the SQL schema and setup steps.

Google Sheets summaries remain optional. New submissions are no longer uploaded to Git.
