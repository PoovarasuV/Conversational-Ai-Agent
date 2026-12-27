
import type { Metadata } from 'next';
import './globals.css';

export const metadata: Metadata = {
  title: 'YUNO AI — Intelligent Assistant',
  description:
    'YUNO AI: Real-time conversational intelligence, persistent memory, hybrid inference and intelligent action management.',
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
