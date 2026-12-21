export interface CloudEventV1<T = Record<string, unknown>> {
  specversion: "1.0";
  id: string;
  source: string;
  type: string;
  time: string;
  datacontenttype: "application/json";
  data: T;
}

export function createCloudEvent<T>(
  type: string,
  source: string,
  data: T,
  id: string
): CloudEventV1<T> {
  return {
    specversion: "1.0",
    id,
    source,
    type,
    time: new Date().toISOString(),
    datacontenttype: "application/json",
    data,
  };
}
