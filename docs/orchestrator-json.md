# Orchestrator: model response format

The proposal-only Orchestrator requests structured JSON from Gemini and JSON object output from DeepSeek. Jarvis validates the result separately; reasoning is not parsed as an answer. If the planner returns an incomplete or invalid answer, Jarvis reports the failure and does not start steps or switch the planner model.

Provider contracts: [Gemini structured output](https://aistudio.google.com/docs/structured-output), [DeepSeek JSON output](https://api-docs.deepseek.com/guides/json_mode/).
