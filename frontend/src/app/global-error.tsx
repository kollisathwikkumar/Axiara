"use client";

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <html lang="en">
      <body
        style={{
          margin: 0,
          minHeight: "100vh",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          padding: "2rem",
          background: "#f7f3f2",
          color: "#281110",
          fontFamily: "system-ui, -apple-system, sans-serif",
        }}
      >
        <main
          style={{
            maxWidth: "28rem",
            width: "100%",
            background: "#fcf9f9",
            border: "1px solid #e2d8d6",
            borderRadius: "1.5rem",
            padding: "2rem",
            textAlign: "center",
          }}
        >
          <p style={{ fontSize: "0.75rem", letterSpacing: "0.08em", textTransform: "uppercase", color: "#8b1b28", fontFamily: "monospace" }}>
            500 · Application Error
          </p>
          <h1 style={{ fontSize: "1.5rem", fontWeight: 600, marginTop: "0.75rem" }}>
            Axiara ran into an unexpected problem.
          </h1>
          <p style={{ fontSize: "0.875rem", lineHeight: 1.6, color: "#5e3839", marginTop: "0.75rem" }}>
            Please retry loading the page. No verification claim was modified by this error.
          </p>
          {error.digest && (
            <p style={{ fontSize: "0.7rem", fontFamily: "monospace", color: "#7a6364", marginTop: "0.5rem" }}>
              Reference: {error.digest}
            </p>
          )}
          <button
            type="button"
            onClick={reset}
            style={{
              marginTop: "1.25rem",
              height: "2.5rem",
              padding: "0 1.25rem",
              borderRadius: "9999px",
              border: "none",
              background: "#281110",
              color: "#ffffff",
              fontSize: "0.875rem",
              fontWeight: 500,
              cursor: "pointer",
            }}
          >
            Reload
          </button>
        </main>
      </body>
    </html>
  );
}
