"use client";

import { useParams } from "next/navigation";
import { ChatPane } from "@/components/chat/ChatPane";

export default function ChatSessionPage() {
  const params = useParams<{ id: string }>();
  const sessionId = typeof params.id === "string" ? params.id : "";
  return <ChatPane key={sessionId} sessionId={sessionId} />;
}
