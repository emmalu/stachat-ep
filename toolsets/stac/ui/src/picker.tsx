import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { callTool, onData, type CallToolResult } from "@developmentseed/mcp-view";

import { DescribePanel, type DescribeResult } from "./describe-panel";
import "./styles.css";

// Mirror SearchCollectionsResult in tools.py. The host injects structuredContent.
interface CollectionCard {
  catalog: string;
  catalog_title: string;
  id: string;
  title: string;
  description: string;
  start: string;
  end: string;
  mappable: boolean;
}

interface SearchCollectionsResult {
  message: string;
  collections?: CollectionCard[];
}

type Opened =
  | { kind: "loading"; card: CollectionCard }
  | { kind: "loaded"; card: CollectionCard; data: DescribeResult }
  | { kind: "failed"; card: CollectionCard; error: string };

const year = (iso: string) => iso.slice(0, 10);

function dates(card: CollectionCard): string {
  if (!card.start && !card.end) return "no dates";
  return `${card.start ? year(card.start) : "…"} → ${card.end ? year(card.end) : "ongoing"}`;
}

function errorText(result: CallToolResult): string {
  const text = result.content?.find((c) => c.type === "text");
  return text && "text" in text ? text.text : "The description could not be loaded.";
}

function Card({ card, onPick }: { card: CollectionCard; onPick: () => void }) {
  return (
    <li className="card">
      <div className="card-head">
        <strong>{card.title}</strong>
        {!card.mappable && <span className="badge">not mappable</span>}
      </div>
      <div className="muted">
        {card.catalog_title} · {dates(card)}
      </div>
      <p className="description">{card.description}</p>
      <div className="card-foot">
        <code className="muted">{card.id}</code>
        <button type="button" onClick={onPick}>
          Select
        </button>
      </div>
    </li>
  );
}

function App() {
  const [data, setData] = useState<SearchCollectionsResult | null>(null);
  const [opened, setOpened] = useState<Opened | null>(null);
  useEffect(() => {
    onData<SearchCollectionsResult>(setData);
  }, []);

  // A pick opens the card's description here, through the host's tools/call:
  // nothing is posted to the chat and no model turn is spent.
  const pick = async (card: CollectionCard) => {
    setOpened({ kind: "loading", card });
    try {
      const result = await callTool("describe", { catalog: card.catalog, collection_id: card.id });
      setOpened(
        result.isError || !result.structuredContent
          ? { kind: "failed", card, error: errorText(result) }
          : { kind: "loaded", card, data: result.structuredContent as unknown as DescribeResult },
      );
    } catch (error) {
      setOpened({ kind: "failed", card, error: String(error) });
    }
  };

  if (!data) return <div className="caption">Waiting for the tool result…</div>;
  const cards = data.collections ?? [];
  if (!cards.length) return <div className="caption">{data.message}</div>;

  if (opened) {
    return (
      <>
        <div className="caption">
          <button type="button" className="back" onClick={() => setOpened(null)}>
            ← All {cards.length} results
          </button>
        </div>
        {opened.kind === "loading" && (
          <div className="caption">
            <div className="status loading" role="status">
              Reading every item of {opened.card.title}…
            </div>
          </div>
        )}
        {opened.kind === "failed" && (
          <div className="caption">
            <div className="status failed" role="alert">
              {opened.error}
            </div>
          </div>
        )}
        {opened.kind === "loaded" && <DescribePanel data={opened.data} />}
      </>
    );
  }
  return (
    <ul className="cards">
      {cards.map((card) => (
        <Card key={`${card.catalog}/${card.id}`} card={card} onPick={() => pick(card)} />
      ))}
    </ul>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
