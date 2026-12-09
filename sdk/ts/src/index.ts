export interface ProxyHealth {
  status: string;
  trace: string;
  trace_id: string;
  remaining_steps: number;
}

export class AgentVCRProxyClient {
  public readonly baseUrl: string;

  constructor(baseUrl = "http://127.0.0.1:8787") {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
  }

  /** Base URL ready to pass as `baseURL` to the official OpenAI TypeScript SDK. */
  openaiBaseUrl(): string {
    return `${this.baseUrl}/v1`;
  }

  async health(): Promise<ProxyHealth> {
    const res = await fetch(`${this.baseUrl}/_agentvcr/health`);
    if (!res.ok) {
      throw new Error(`AgentVCR proxy health check failed: ${res.status}`);
    }
    return (await res.json()) as ProxyHealth;
  }

  async reset(): Promise<void> {
    const res = await fetch(`${this.baseUrl}/_agentvcr/reset`, { method: "POST" });
    if (!res.ok) {
      throw new Error(`AgentVCR proxy reset failed: ${res.status}`);
    }
  }
}
