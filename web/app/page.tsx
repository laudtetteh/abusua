const API_BASE_URL = process.env.API_BASE_URL ?? "http://api:8000";
const SYNTHETIC_SESSION_TOKEN = process.env.SYNTHETIC_SESSION_TOKEN ?? "";
const WEB_API_TIMEOUT_MS = 2000;

interface Person {
  id: string;
  tenant_id: string;
  node_id: string;
  name: string;
}

interface SessionView {
  status: "signed-in" | "unavailable";
  tenantId: string | null;
  people: Person[];
}

async function loadSyntheticSession(): Promise<SessionView> {
  try {
    const response = await fetch(`${API_BASE_URL}/spike/people`, {
      cache: "no-store",
      headers: { Authorization: `Bearer ${SYNTHETIC_SESSION_TOKEN}` },
      signal: AbortSignal.timeout(WEB_API_TIMEOUT_MS),
    });

    if (!response.ok) {
      return { status: "unavailable", tenantId: null, people: [] };
    }

    const people = (await response.json()) as Person[];
    return {
      status: "signed-in",
      tenantId: people[0]?.tenant_id ?? null,
      people,
    };
  } catch {
    return { status: "unavailable", tenantId: null, people: [] };
  }
}

export default async function Home() {
  const session = await loadSyntheticSession();
  const signedIn = session.status === "signed-in";

  return (
    <main>
      <h1>Abusua web baseline</h1>
      <p>Disposable local scaffold for the synthetic tenant session boundary.</p>
      <section aria-labelledby="session-heading">
        <h2 id="session-heading">Synthetic session</h2>
        <p data-testid="session-status">
          Status: {signedIn ? "signed-in" : "API unavailable"}
        </p>
        <p data-testid="tenant-id">Tenant: {session.tenantId ?? "unavailable"}</p>
      </section>
      <section aria-labelledby="people-heading">
        <h2 id="people-heading">Visible synthetic people</h2>
        {signedIn ? (
          <ul>
            {session.people.map((person) => (
              <li key={person.id}>
                {person.name} ({person.node_id})
              </li>
            ))}
          </ul>
        ) : (
          <p>The API session boundary is unavailable. Try again when the API is healthy.</p>
        )}
      </section>
    </main>
  );
}
