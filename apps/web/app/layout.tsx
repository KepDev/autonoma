export const metadata = { title: "Autonoma", description: "AI QA Engineer agent" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr">
      <body style={{ fontFamily: "system-ui, sans-serif", margin: 0, background: "#0b0b0f", color: "#e8e8ea" }}>
        {children}
      </body>
    </html>
  );
}
