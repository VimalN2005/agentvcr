# AgentVCR TypeScript SDK

Lightweight zero-dependency wrapper for replaying recorded AgentVCR traces in Node.js / TypeScript via `agentvcr proxy`:

```ts
import OpenAI from "openai";
import { AgentVCRProxyClient } from "agentvcr";

const vcr = new AgentVCRProxyClient("http://127.0.0.1:8787");
await vcr.reset();

const client = new OpenAI({
  apiKey: "replayed-offline",
  baseURL: vcr.openaiBaseUrl(),
});
```
