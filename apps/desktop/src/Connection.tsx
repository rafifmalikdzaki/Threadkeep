import { useState } from "react";
import { Cable, SquareTerminal } from "lucide-react";
import { useSandbox } from "./sandbox/Host";
import { ThreadkeepClient, type RuntimeInfo } from "./api";
import { Button, Input, Mark, Notice, useAction } from "./ui";

export type Connection = {
  id: string;
  client: ThreadkeepClient;
  runtime: RuntimeInfo;
  tenant: string;
  owner: string;
};
export const defaults = {
  url: "http://127.0.0.1:8000",
  tenant: "local-desktop",
  owner: "research-engineer",
};

export async function connect(
  url: string,
  tenant: string,
  owner: string,
  session = "",
): Promise<Connection> {
  const address = new URL(url);
  if (
    address.protocol !== "http:" ||
    !["127.0.0.1", "localhost"].includes(address.hostname) ||
    address.username ||
    address.password ||
    address.pathname !== "/" ||
    address.search ||
    address.hash
  )
    throw new Error("Use a local API origin such as http://127.0.0.1:8000.");
  const server = new ThreadkeepClient(address.origin, "");
  const runtime = await server.runtimeInfo();
  if (!session && runtime.auth_mode !== "local_dev")
    throw new Error("This server requires a bearer token.");
  const token = session || (await server.mintDevToken(tenant, owner)).token;
  const client = new ThreadkeepClient(address.origin, token);
  if (session) await client.listJobs();
  return {
    id: crypto.randomUUID(),
    client,
    runtime,
    tenant: session ? "Authenticated workspace" : tenant,
    owner: session ? "Bearer session" : owner,
  };
}

export function ConnectionForm({
  current,
  onConnect,
  initialError,
}: {
  current?: Connection;
  onConnect: (next: Connection) => void;
  initialError?: string;
}) {
  const [url, setUrl] = useState(current?.client.baseUrl ?? defaults.url);
  const [tenant, setTenant] = useState(current?.tenant ?? defaults.tenant);
  const [owner, setOwner] = useState(current?.owner ?? defaults.owner);
  const [session, setSession] = useState("");
  const action = useAction();
  return (
    <form
      className="form-stack"
      autoComplete="off"
      onSubmit={(e) => {
        e.preventDefault();
        void action.run(async () =>
          onConnect(
            await connect(
              url.trim(),
              tenant.trim(),
              owner.trim(),
              session.trim(),
            ),
          ),
        );
      }}
    >
      <label>
        Local API address
        <Input
          type="url"
          required
          value={url}
          onChange={(e) => setUrl(e.target.value)}
        />
      </label>
      <div className="fields">
        <label>
          Tenant ID
          <Input
            required={!session}
            maxLength={128}
            pattern="[^:/\\]+"
            disabled={!!session}
            value={tenant}
            onChange={(e) => setTenant(e.target.value)}
          />
        </label>
        <label>
          Principal
          <Input
            required={!session}
            disabled={!!session}
            value={owner}
            onChange={(e) => setOwner(e.target.value)}
          />
        </label>
      </div>
      <label>
        Bearer token{" "}
        <span className="optional">Optional for local development</span>
        <Input
          type="password"
          autoComplete="off"
          value={session}
          placeholder="Kept in memory only"
          onChange={(e) => setSession(e.target.value)}
        />
      </label>
      <p className="caption">
        Leave the token blank to use a local development identity. For a
        protected service, use a local tunnel and a bearer token.
      </p>
      <Notice error={action.error ?? initialError} />
      <footer className="actions">
        <Button
          type="submit"
          loading={action.pending}
          disabled={action.pending}
        >
          <Cable size={16} />
          {current ? "Reconnect" : "Connect"}
        </Button>
      </footer>
    </form>
  );
}

export function Disconnected({
  error,
  onConnect,
}: {
  error: string;
  onConnect: (value: Connection) => void;
}) {
  const sandbox = useSandbox();
  return (
    <main className="offline-shell">
      <div>
        <div className="brand">
          <Mark size={26} />
          Threadkeep
        </div>
        <h1>Connect to your workspace</h1>
        <p className="subtle">
          Start the local services with <code>./scripts/desktop</code> or
          connect to a running API.
        </p>
        <ConnectionForm initialError={error} onConnect={onConnect} />
        <button
          className="inline-link offline-sandbox"
          onClick={() => sandbox.open()}
        >
          <SquareTerminal size={16} />
          Open sandbox offline
        </button>
      </div>
    </main>
  );
}
