"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect } from "react";

export default function MesaRedirectPage() {
  const router = useRouter();

  useEffect(() => {
    router.replace("/app/editor");
  }, [router]);

  return (
    <main style={{ minHeight: "100svh", display: "grid", placeItems: "center", padding: "1.5rem" }}>
      <p className="body-3">
        Redirecionando para o <Link href="/app/editor">editor</Link>…
      </p>
    </main>
  );
}
