import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { onData } from "@developmentseed/mcp-view";

import { DescribePanel, type DescribeResult } from "./describe-panel";

function App() {
  const [data, setData] = useState<DescribeResult | null>(null);
  useEffect(() => {
    onData<DescribeResult>(setData);
  }, []);

  if (!data) return <div className="caption">Waiting for the tool result…</div>;
  return <DescribePanel data={data} />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
