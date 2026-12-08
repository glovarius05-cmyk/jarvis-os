# Choosing the Consensus models

In the web chat, select **Consensus (Multi-AI)**. Choose a **First model (arbiter)** and a **Second model** from the connected API or local models. You can reverse their roles with **Swap models**. The ordinary chat model is not changed. This is a web chat setting; it does not change the model used by Gemini Live.

Both selected models receive the request in parallel. The first model receives the two answers and synthesizes the result. The selected pair does not use automatic provider fallback. If only one returns a usable answer after a provider error, the existing Consensus shortcut can return that answer. The consensus matrix is an assessment, not independent fact verification.

CLI agents are not selectable in this control because they have separate execution permissions and can run local actions. The new control preserves the regular chat tool security policy. Depending on your chosen providers, your chat may be shared with two services and use more of your API quota.

The web client sends the first member using the existing `provider` and `model` fields, and the second as `consensus_peer: {provider, model}` on a `mode: "consensus"` chat turn. This optional field works for WebSocket and HTTP chat. Clients that omit it retain the existing automatic pairing. Invalid pairs are rejected before a chat turn starts.
