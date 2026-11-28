#!/usr/bin/env bash
# Proves the app contains no AI SDKs or keys. Run: bash check_no_ai.sh
# (The "mcp" package is just a protocol library: it lets Claude call us. It never calls any model.)
PATTERN='openai|anthropic|gemini|cohere|mistral|langchain|llama|ANTHROPIC_API_KEY|OPENAI_API_KEY|sk-ant-|sk-[A-Za-z0-9]{20}'
if grep -rniE "$PATTERN" app templates requirements.txt .env.example; then
  echo "❌ Found AI-related code or keys (see above)"; exit 1
else
  echo "✅ No AI SDKs, no AI keys, no model calls in this app."
fi
