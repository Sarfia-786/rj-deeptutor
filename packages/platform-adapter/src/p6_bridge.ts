import { createCloudEvent, type CloudEventV1 } from "./cloudevents_emitter.js";
import { buildSes2Fallback, type Ses2FallbackEnvelope } from "./fallback_guard.js";

export interface BootstrapConfig {
  baseUrl: string;
  oidcToken: string;
  zedToken?: string;
}

export class PlatformAdapter {
  private readonly cfg: BootstrapConfig;

  private constructor(cfg: BootstrapConfig) {
    this.cfg = cfg;
  }

  static bootstrap(cfg: BootstrapConfig): PlatformAdapter {
    if (!cfg.oidcToken || cfg.oidcToken.trim().length < 16) {
      throw new Error("PlatformAdapter.bootstrap requires a valid OIDC token.");
    }
    return new PlatformAdapter(cfg);
  }

  buildHopEvent(hopType: string, payload: Record<string, unknown>, id: string): CloudEventV1 {
    return createCloudEvent(hopType, "urn:strataiq:r42:deeptutor", payload, id);
  }

  fallback(ownerCode: string, correlationId: string, detail: string): Ses2FallbackEnvelope {
    return buildSes2Fallback(ownerCode, correlationId, detail);
  }
}
