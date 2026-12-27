
'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import rehypeHighlight from 'rehype-highlight';

import {
  Activity,
  Bot,
  Brain,
  Check,
  Clock3,
  Cpu,
  GitBranch,
  LayoutDashboard,
  Mic,
  MicOff,
  MoreHorizontal,
  Plus,
  Radio,
  Send,
  Settings2,
  ShieldCheck,
  Sparkles,
  Square,
  Trash2,
  Volume2,
  WandSparkles,
  X,
  Zap,
  Copy,
} from 'lucide-react';


type YunoSpeechRecognitionEvent = {
  resultIndex: number;
  results: ArrayLike<
    ArrayLike<{
      transcript: string;
    }>
  >;
};

type YunoSpeechRecognition = {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((event: YunoSpeechRecognitionEvent) => void) | null;
  onend: (() => void) | null;
  onerror: (() => void) | null;
  start: () => void;
  stop: () => void;
};

type YunoSpeechRecognitionConstructor = new () => YunoSpeechRecognition;

type YunoSpeechRecognitionWindow = Window & {
  SpeechRecognition?: YunoSpeechRecognitionConstructor;
  webkitSpeechRecognition?: YunoSpeechRecognitionConstructor;
};

type Message = {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  route?: string;
  streaming?: boolean;
  interrupted?: boolean;
};

type Action = {
  id: string;
  description: string;
  due_at: string;
  status: string;
  revision: number;
  logical_key: string;
};

type Memory = {
  id: number;
  memory_key: string;
  value: string;
  category: string;
  updated_at: string;
};

const API =
  process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';


/* --------------------------------------------------
   MARKDOWN RESPONSE RENDERER
-------------------------------------------------- */

function MarkdownContent({ content }: { content: string }) {
  return (
    <div className="markdown-content">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[rehypeHighlight]}
        components={{
          pre({ children }) {
            const codeText = String(children)
              .replace(/<[^>]*>/g, '')
              .replace(/\n$/, '');

            return (
              <div className="markdown-code-block">
                <button
                  className="code-copy-btn"
                  onClick={() => {
                    navigator.clipboard.writeText(codeText);
                  }}
                  title="Copy code"
                  type="button"
                >
                  <Copy size={13} />
                  Copy
                </button>
                <pre>{children}</pre>
              </div>
            );
          },

          code({ className, children, ...props }) {
            const isBlock = Boolean(className);

            return (
              <code
                className={
                  isBlock
                    ? className
                    : 'markdown-inline-code'
                }
                {...props}
              >
                {children}
              </code>
            );
          },

          a({ href, children }) {
            return (
              <a
                href={href}
                target="_blank"
                rel="noopener noreferrer"
              >
                {children}
              </a>
            );
          },

          table({ children }) {
            return (
              <div className="markdown-table-wrap">
                <table>{children}</table>
              </div>
            );
          },
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}


/* --------------------------------------------------
   APPLICATION
-------------------------------------------------- */

export default function Home() {
  const [view, setView] = useState<
    'chat' | 'actions' | 'memory' | 'architecture'
  >('chat');

  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState('');
  const [connected, setConnected] = useState(false);
  const [busy, setBusy] = useState(false);
  const [route, setRoute] = useState('local');
  const [actions, setActions] = useState<Action[]>([]);
  const [memories, setMemories] = useState<Memory[]>([]);
  const [health, setHealth] = useState<any>(null);
  const [toast, setToast] = useState('');
  const [listening, setListening] = useState(false);
  const [memoryKey, setMemoryKey] = useState('');
  const [memoryValue, setMemoryValue] = useState('');
  const [editingId, setEditingId] = useState<string | null>(null);
  const [showDetails, setShowDetails] = useState(false);

  const socket = useRef<WebSocket | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const recognition = useRef<any>(null);
  const currentVersion = useRef<number>(0);
  // Client-side request identity prevents late events from an older request
  // from appearing after a newer prompt has been submitted.
  const activeRequestId = useRef<string | null>(null);
  const stoppedRequestIds = useRef<Set<string>>(new Set());

  const conversationId = 'yuno-main';

  const notify = useCallback((message: string) => {
    setToast(message);
    window.setTimeout(() => setToast(''), 3200);
  }, []);

  const refreshActions = useCallback(async () => {
    try {
      const response = await fetch(
        `${API}/api/actions?conversation_id=${conversationId}`
      );

      const data = await response.json();
      setActions(data.actions || []);
    } catch {
      // Keep the last successfully loaded actions.
    }
  }, []);

  const refreshMemories = useCallback(async () => {
    try {
      const response = await fetch(`${API}/api/memories`);
      const data = await response.json();
      setMemories(data.memories || []);
    } catch {
      // Keep the last successfully loaded memories.
    }
  }, []);

  const refreshHealth = useCallback(async () => {
    try {
      const response = await fetch(`${API}/api/health`);
      setHealth(await response.json());
    } catch {
      setHealth(null);
    }
  }, []);

  /* WebSocket connection and message handling */

  useEffect(() => {
    let alive = true;

    fetch(
      `${API}/api/conversations/${conversationId}/messages`
    )
      .then((response) => response.json())
      .then((data) => {
        if (alive) {
          setMessages(
            (data.messages || []).map((message: any) => ({
              id: String(message.id),
              role: message.role,
              content: message.content,
              route: message.provider,
            }))
          );
        }
      })
      .catch(() => {});

    refreshActions();
    refreshMemories();
    refreshHealth();

    const wsUrl =
      API.replace(/^http/, 'ws') +
      `/ws/${conversationId}`;

    const ws = new WebSocket(wsUrl);
    socket.current = ws;

    ws.onopen = () => setConnected(true);
    ws.onclose = () => setConnected(false);
    ws.onerror = () => setConnected(false);

    ws.onmessage = (event) => {
      const data = JSON.parse(event.data);
      const requestId = data.request_id as string | undefined;

      const isCurrentRequest =
        Boolean(requestId) && requestId === activeRequestId.current;
      const isStoppedRequest =
        Boolean(requestId) && stoppedRequestIds.current.has(requestId);

      if (data.type === 'generation_start') {
        if (!isCurrentRequest || isStoppedRequest) return;

        currentVersion.current = data.version;
        setBusy(true);
        setRoute(data.route);
        setMessages((previous) => [
          ...previous,
          {
            id: `stream-${requestId}`,
            role: 'assistant',
            content: '',
            route: data.route,
            streaming: true,
          },
        ]);
        return;
      }

      if (data.type === 'token') {
        if (
          !isCurrentRequest ||
          isStoppedRequest ||
          data.version !== currentVersion.current
        ) return;

        setMessages((previous) =>
          previous.map((message) =>
            message.id === `stream-${requestId}`
              ? { ...message, content: message.content + data.text, route: data.route }
              : message
          )
        );
        return;
      }

      if (data.type === 'generation_complete') {
        if (
          !isCurrentRequest ||
          isStoppedRequest ||
          data.version !== currentVersion.current
        ) return;

        setBusy(false);
        setMessages((previous) =>
          previous.map((message) =>
            message.id === `stream-${requestId}`
              ? { ...message, streaming: false, route: data.route }
              : message
          )
        );
        return;
      }

      if (data.type === 'generation_cancelled') {
        setMessages((previous) =>
          previous.map((message) =>
            message.id === `stream-${requestId}`
              ? { ...message, streaming: false, interrupted: true }
              : message
          )
        );
        if (isCurrentRequest) setBusy(false);
        return;
      }

      if (data.type === 'generation_error') {
        if (
          !isCurrentRequest ||
          isStoppedRequest ||
          data.version !== currentVersion.current
        ) return;

        setBusy(false);
        setMessages((previous) => [
          ...previous,
          {
            id: `error-${requestId}`,
            role: 'assistant',
            content: `I couldn't complete that request. ${data.message}`,
            interrupted: true,
          },
        ]);
        return;
      }

      if (data.type === 'action_update') {
        if (!isCurrentRequest || isStoppedRequest) return;
        refreshActions();
        notify(`Reminder saved: ${data.action.description}`);
        return;
      }

      if (data.type === 'memory_update') {
        if (!isCurrentRequest || isStoppedRequest) return;
        refreshMemories();
        notify('Persistent memory updated');
      }
    };

    return () => {
      alive = false;
      ws.close();

      if (socket.current === ws) {
        socket.current = null;
      }
    };
  }, [
    refreshActions,
    refreshMemories,
    refreshHealth,
    notify,
  ]);

  /* Only the centre chat conversation scrolls. */

  useEffect(() => {
    scrollRef.current?.scrollTo({
      top: scrollRef.current.scrollHeight,
      behavior: 'smooth',
    });
  }, [messages]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      refreshActions();
      refreshHealth();
    }, 7000);

    return () => window.clearInterval(timer);
  }, [refreshActions, refreshHealth]);

  /* Chat actions */

  const sendMessage = useCallback(
    (value?: string) => {
      const text = (value ?? input).trim();
      if (!text) return;

      if (
        !socket.current ||
        socket.current.readyState !== WebSocket.OPEN
      ) {
        notify('Backend is not connected. Start the API server first.');
        return;
      }

      const previousRequestId = activeRequestId.current;
      if (previousRequestId) {
        stoppedRequestIds.current.add(previousRequestId);
        setMessages((previous) =>
          previous.map((message) =>
            message.id === `stream-${previousRequestId}` && message.streaming
              ? { ...message, streaming: false, interrupted: true }
              : message
          )
        );
      }

      const requestId =
        typeof crypto !== 'undefined' && 'randomUUID' in crypto
          ? crypto.randomUUID()
          : `req-${Date.now()}-${Math.random().toString(16).slice(2)}`;

      activeRequestId.current = requestId;
      currentVersion.current = -1;

      if (editingId) {
        setMessages((previous) =>
          previous.filter((message) => message.id !== editingId)
        );
        setEditingId(null);
      }

      setMessages((previous) => [
        ...previous,
        {
          id: `local-${requestId}`,
          role: 'user',
          content: text,
        },
      ]);

      socket.current.send(
        JSON.stringify({
          type: 'user_message',
          content: text,
          request_id: requestId,
        })
      );

      setInput('');
      setBusy(true);
    },
    [input, editingId, notify]
  );

  const stop = () => {
    const requestId = activeRequestId.current;

    if (requestId) {
      stoppedRequestIds.current.add(requestId);
      setMessages((previous) =>
        previous.map((message) =>
          message.id === `stream-${requestId}` && message.streaming
            ? { ...message, streaming: false, interrupted: true }
            : message
        )
      );
    }

    currentVersion.current = -1;
    socket.current?.send(
      JSON.stringify({
        type: 'cancel',
        request_id: requestId,
      })
    );
    setBusy(false);
  };

  /* Voice input */

  const startVoice = () => {
    const speechWindow = window as YunoSpeechRecognitionWindow;
    const Recognition =
      speechWindow.SpeechRecognition ||
      speechWindow.webkitSpeechRecognition;

    if (!Recognition) {
      notify(
        'Speech recognition is not supported in this browser. Try Chrome.'
      );
      return;
    }

    if (listening) {
      recognition.current?.stop();
      setListening(false);
      return;
    }

    const recognizer = new Recognition();

    recognition.current = recognizer;
    recognizer.lang = 'en-IN';
    recognizer.interimResults = true;
    recognizer.continuous = false;

    recognizer.onresult = (event) => {
      let finalText = '';

      for (
        let index = event.resultIndex;
        index < event.results.length;
        index++
      ) {
        finalText += event.results[index][0].transcript;
      }

      setInput(finalText);
    };

    recognizer.onend = () => setListening(false);
    recognizer.onerror = () => setListening(false);

    recognizer.start();
    setListening(true);
  };

  const speak = (text: string) => {
    if (!('speechSynthesis' in window)) {
      notify('Speech synthesis is not supported.');
      return;
    }

    window.speechSynthesis.cancel();

    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = 'en-IN';

    window.speechSynthesis.speak(utterance);
  };

  /* Memory operations */

  const saveMemory = async () => {
    if (!memoryKey.trim() || !memoryValue.trim()) return;

    try {
      const response = await fetch(`${API}/api/memories`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          key: memoryKey,
          value: memoryValue,
          category: 'profile',
        }),
      });

      if (!response.ok) throw new Error();

      setMemoryKey('');
      setMemoryValue('');

      refreshMemories();
      notify('Memory saved');
    } catch {
      notify('Could not save memory');
    }
  };

  const deleteMemory = async (id: number) => {
    try {
      const response = await fetch(
        `${API}/api/memories/${id}`,
        { method: 'DELETE' }
      );

      if (!response.ok) throw new Error();

      refreshMemories();
      notify('Memory removed');
    } catch {
      notify('Could not remove memory');
    }
  };

  /* Reminder operations */

  const cancelAction = async (id: string) => {
    try {
      const response = await fetch(
        `${API}/api/actions/${id}/cancel`,
        { method: 'POST' }
      );

      if (response.ok) {
        refreshActions();
        notify('Reminder cancelled');
      }
    } catch {
      notify('Could not cancel reminder');
    }
  };

  const editMessage = (message: Message) => {
    setInput(message.content);
    setEditingId(message.id);

    notify(
      'Edit your instruction and send it again.'
    );
  };

  const activeActions = useMemo(
    () => actions.filter((action) => action.status === 'scheduled'),
    [actions]
  );

  return (
    <main className="app-shell">
      <style jsx global>{`
        /* Readability pass: larger type throughout YUNO */
        .app-shell {
          font-size: 15px;
        }

        .sidebar .nav-item {
          font-size: 14px;
          min-height: 44px;
        }

        .brand-tagline,
        .sidebar-safety p,
        .sidebar-profile {
          font-size: 13px;
        }

        .topbar {
          font-size: 15px;
        }

        .chat-header {
          font-size: 15px;
        }

        .chat-scroll {
          font-size: 16px;
        }

        .message-row {
          gap: 13px;
        }

        .bubble {
          font-size: 16px;
          line-height: 1.8;
        }

        .user-message-text {
          font-size: 16px;
          line-height: 1.75;
        }

        .markdown-content {
          font-size: 16px;
          line-height: 1.8;
          overflow-wrap: anywhere;
        }

        .markdown-content p {
          margin: 0 0 15px;
        }

        .markdown-content p:last-child {
          margin-bottom: 0;
        }

        .markdown-content h1 {
          font-size: 1.65rem;
          line-height: 1.3;
          font-weight: 750;
          margin: 24px 0 13px;
        }

        .markdown-content h2 {
          font-size: 1.4rem;
          line-height: 1.35;
          font-weight: 750;
          margin: 22px 0 11px;
        }

        .markdown-content h3 {
          font-size: 1.18rem;
          line-height: 1.4;
          font-weight: 700;
          margin: 19px 0 9px;
        }

        .markdown-content ul,
        .markdown-content ol {
          padding-left: 1.65rem;
          margin: 10px 0 17px;
        }

        .markdown-content li {
          padding-left: 3px;
          margin: 6px 0;
        }

        .markdown-content blockquote {
          margin: 17px 0;
          padding: 12px 17px;
          border-left: 4px solid #8b5cf6;
          background: #f7f5ff;
          border-radius: 0 10px 10px 0;
          color: #475569;
        }

        .markdown-content hr {
          border: 0;
          border-top: 1px solid #e2e8f0;
          margin: 22px 0;
        }

        .markdown-content table {
          font-size: 14px;
          line-height: 1.55;
        }

        .markdown-content th,
        .markdown-content td {
          padding: 10px 13px;
        }

        .markdown-content pre {
          font-size: 13.5px;
          line-height: 1.65;
        }

        .markdown-inline-code {
          font-size: 0.9em;
        }

        .message-meta,
        .composer-wrap,
        .composer-wrap textarea {
          font-size: 13px;
        }

        .suggestion {
          font-size: 14px;
          min-height: 46px;
        }

        .side-panel {
          font-size: 14px;
        }

        .side-panel .metric-card,
        .side-panel .action-card {
          font-size: 13px;
        }

        @media (max-width: 760px) {
          .bubble,
          .user-message-text,
          .markdown-content {
            font-size: 15px;
          }

          .markdown-content h1 {
            font-size: 1.45rem;
          }

          .markdown-content h2 {
            font-size: 1.25rem;
          }
        }
      `}</style>

      {/* LEFT FIXED SIDEBAR */}

      <aside className="sidebar">

        <div className="brand-section">
          <div className="brand-mark">
            <Sparkles size={21} />
          </div>

          <div className="brand-copy">
            <div className="font-display brand-name">
              YUNO<span>.</span>
            </div>

            <div className="brand-tagline">
              Intelligence, in sync
            </div>
          </div>
        </div>

        <div className="nav-caption">
          Workspace
        </div>

        <nav className="sidebar-nav">

          <button
            className={`nav-item ${view === 'chat' ? 'active' : ''}`}
            onClick={() => setView('chat')}
          >
            <LayoutDashboard size={18} />
            <span className="nav-copy">Assistant</span>
          </button>

          <button
            className={`nav-item ${view === 'actions' ? 'active' : ''}`}
            onClick={() => setView('actions')}
          >
            <Clock3 size={18} />
            <span className="nav-copy">Action center</span>

            <span className="nav-count">
              {activeActions.length}
            </span>
          </button>

          <button
            className={`nav-item ${view === 'memory' ? 'active' : ''}`}
            onClick={() => setView('memory')}
          >
            <Brain size={18} />
            <span className="nav-copy">Memory vault</span>
          </button>

          <button
            className={`nav-item ${view === 'architecture' ? 'active' : ''}`}
            onClick={() => setView('architecture')}
          >
            <GitBranch size={18} />
            <span className="nav-copy">AI routing</span>
          </button>

        </nav>

        <div className="sidebar-safety bottom-copy">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <ShieldCheck size={16} className="text-emerald-300" />
            Safe by design
          </div>

          <p>
            Every instruction is versioned. Stale work is cancelled
            before it can commit.
          </p>
        </div>

        <div className="sidebar-profile">
          <div className="profile-avatar">Y</div>

          <div className="brand-copy">
            <div className="text-sm font-semibold">
              Local workspace
            </div>

            <div className="text-[11px] text-slate-400">
              Private prototype
            </div>
          </div>

          <MoreHorizontal
            size={18}
            className="ml-auto text-slate-400 brand-copy"
          />
        </div>

        <div className="developer-credit">
          Developed By Poovarasu V
        </div>

      </aside>


      {/* MAIN CONTENT */}

      <section className="main-area">

        <header className="topbar">

          <div>
            <div className="font-display text-[19px] font-bold">
              {view === 'chat'
                ? 'Good afternoon.'
                : view === 'actions'
                ? 'Action center'
                : view === 'memory'
                ? 'Memory vault'
                : 'Hybrid intelligence'}
            </div>

            <div className="text-xs text-slate-500 mt-0.5">
              {view === 'chat'
                ? 'Your thoughts, connected to intelligent action.'
                : 'Manage the systems behind your YUNO assistant.'}
            </div>
          </div>

          <div className="flex items-center gap-3">

            <div className="hidden sm:flex items-center gap-2 text-xs text-slate-500">
              <span
                className={`status-dot ${
                  connected ? '' : '!bg-amber-400'
                }`}
              />

              {connected ? 'Realtime connected' : 'Connecting'}
            </div>

            <div className="pill bg-violet-50 text-violet-700">
              <Sparkles size={12} />
              YUNO AI
            </div>

          </div>

        </header>


        <div className="workspace">

          {/* CHAT VIEW */}

          {view === 'chat' && (
            <section className="panel chat-panel">

              <div className="chat-header">

                <div className="flex items-center gap-3">

                  <div className="chat-header-icon">
                    <Bot size={21} />
                  </div>

                  <div>
                    <div className="font-display font-bold text-[16px]">
                      YUNO Assistant
                    </div>

                    <div className="text-xs text-slate-500 mt-0.5">
                      Context-aware · Interruptible · Hybrid AI
                    </div>
                  </div>

                </div>

                <button
                  onClick={() => setShowDetails(!showDetails)}
                  className="icon-btn"
                  title="Conversation details"
                >
                  <Settings2 size={17} />
                </button>

              </div>

              {showDetails && (
                <div className="mx-6 mt-4 p-4 rounded-xl bg-slate-50 border border-slate-100 text-xs text-slate-600 grid grid-cols-2 gap-2">

                  <div>
                    <b>Conversation ID</b>
                    <br />
                    {conversationId}
                  </div>

                  <div>
                    <b>Active route</b>
                    <br />
                    {route}
                  </div>

                  <div>
                    <b>Local model</b>
                    <br />
                    {health?.local_model || 'Qwen 3 8B'}
                  </div>

                  <div>
                    <b>Cloud model</b>
                    <br />
                    {health?.cloud_model || 'Gemini'}
                  </div>

                </div>
              )}


              {/* ONLY THIS AREA SCROLLS */}

              <div className="chat-scroll" ref={scrollRef}>

                {messages.length === 0 ? (

                  <div className="empty-state">

                    <div className="empty-icon">
                      <WandSparkles size={31} />
                    </div>

                    <div className="font-display text-[25px] font-bold tracking-tight">
                      What can I help you with?
                    </div>

                    <p className="text-[14px] leading-relaxed text-slate-500 mt-2 mb-7">
                      Ask a question, create a reminder, or tell me
                      something worth remembering. You can interrupt
                      me at any time.
                    </p>

                    <div className="grid sm:grid-cols-2 gap-2 text-left">

                      <button
                        className="suggestion"
                        onClick={() =>
                          setInput('Remind me to call Rahul at 6 PM.')
                        }
                      >
                        <Clock3 size={15} className="inline mr-2 text-violet-500" />
                        Create a reminder
                      </button>

                      <button
                        className="suggestion"
                        onClick={() =>
                          setInput(
                            'Remember that my preferred programming language is Python.'
                          )
                        }
                      >
                        <Brain size={15} className="inline mr-2 text-violet-500" />
                        Save a memory
                      </button>

                      <button
                        className="suggestion"
                        onClick={() =>
                          setInput(
                            'Explain how optimistic concurrency control prevents stale actions.'
                          )
                        }
                      >
                        <ShieldCheck size={15} className="inline mr-2 text-violet-500" />
                        Explore action safety
                      </button>

                      <button
                        className="suggestion"
                        onClick={() =>
                          setInput(
                            'Compare local and cloud inference for an AI assistant.'
                          )
                        }
                      >
                        <GitBranch size={15} className="inline mr-2 text-violet-500" />
                        Compare AI routing
                      </button>

                    </div>

                  </div>

                ) : (

                  messages.map((message) => (

                    <div
                      key={message.id}
                      className={`message-row ${
                        message.role === 'user' ? 'user' : ''
                      }`}
                    >

                      <div className="avatar">
                        {message.role === 'user'
                          ? 'P'
                          : <Sparkles size={17} />}
                      </div>

                      <div className="message-content-wrap">

                        <div
                          className={`bubble ${
                            message.role === 'user'
                              ? 'user-bubble'
                              : 'assistant-bubble'
                          }`}
                        >

                          {message.role === 'assistant' ? (

                            message.content ? (
                              <MarkdownContent
                                content={message.content}
                              />
                            ) : (
                              message.streaming && (
                                <span className="thinking-indicator">
                                  Thinking…
                                </span>
                              )
                            )

                          ) : (

                            <div className="user-message-text">
                              {message.content}
                            </div>

                          )}

                          {message.streaming && (
                            <span className="streaming-cursor" />
                          )}

                          {message.interrupted && (
                            <div className="interrupted-label">
                              Response interrupted
                            </div>
                          )}

                        </div>

                        <div
                          className={`message-meta ${
                            message.role === 'user'
                              ? 'justify-end'
                              : ''
                          }`}
                        >

                          {message.role === 'assistant' &&
                            message.route && (
                              <span className="uppercase tracking-wider font-bold">
                                {message.route} model
                              </span>
                            )}

                          {message.role === 'user' && (
                            <button
                              onClick={() => editMessage(message)}
                              className="hover:text-violet-600"
                            >
                              Edit instruction
                            </button>
                          )}

                          {message.role === 'assistant' &&
                            message.content && (
                              <button
                                onClick={() => speak(message.content)}
                                className="hover:text-violet-600 flex items-center gap-1"
                              >
                                <Volume2 size={11} />
                                Listen
                              </button>
                            )}

                        </div>

                      </div>

                    </div>

                  ))

                )}

              </div>


              {/* CHAT COMPOSER */}

              <div className="composer-wrap">

                <div className="flex items-center justify-between mb-2 px-1">

                  <div className="text-[11px] text-slate-400 flex items-center gap-2">
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />

                    {busy
                      ? 'Generating — new messages interrupt automatically'
                      : 'Ready for your next instruction'}
                  </div>

                  <div className="text-[11px] text-slate-400">
                    Enter to send · Shift + Enter for new line
                  </div>

                </div>

                <div className="composer">

                  <button
                    className={`icon-btn ${
                      listening
                        ? '!bg-rose-50 !text-rose-600'
                        : ''
                    }`}
                    title="Voice input"
                    onClick={startVoice}
                  >
                    {listening
                      ? <MicOff size={18} />
                      : <Mic size={18} />}
                  </button>

                  <textarea
                    value={input}
                    onChange={(event) => setInput(event.target.value)}
                    onKeyDown={(event) => {
                      if (
                        event.key === 'Enter' &&
                        !event.shiftKey
                      ) {
                        event.preventDefault();
                        sendMessage();
                      }
                    }}
                    placeholder={
                      editingId
                        ? 'Edit your instruction…'
                        : 'Message YUNO anything…'
                    }
                    rows={1}
                  />

                  {busy && (
                    <button
                      className="icon-btn !bg-rose-50 !text-rose-600"
                      title="Stop generation"
                      onClick={stop}
                    >
                      <Square size={15} />
                    </button>
                  )}

                  <button
                    className="send-btn"
                    onClick={() => sendMessage()}
                    title="Send message"
                  >
                    <Send size={18} />
                  </button>

                </div>

                <div className="text-[10px] text-slate-400 mt-2 px-1">
                  YUNO can make mistakes. Verify important information
                  and scheduled actions.
                </div>

              </div>

            </section>
          )}


          {/* ACTION CENTRE */}

          {view === 'actions' && (
            <section className="panel view-panel">

              <div className="flex items-start justify-between mb-7">
                <div>
                  <div className="font-display text-2xl font-bold">
                    Action center
                  </div>

                  <p className="text-sm text-slate-500 mt-1">
                    Versioned reminders with duplicate-safe execution.
                  </p>
                </div>

                <div className="pill bg-emerald-50 text-emerald-700">
                  <ShieldCheck size={13} />
                  Idempotent
                </div>
              </div>

              <div className="grid sm:grid-cols-3 gap-3 mb-7">

                <div className="metric-card">
                  <div className="tiny-label">Scheduled</div>
                  <div className="font-display text-3xl font-bold mt-1">
                    {actions.filter(a => a.status === 'scheduled').length}
                  </div>
                </div>

                <div className="metric-card">
                  <div className="tiny-label">Triggered</div>
                  <div className="font-display text-3xl font-bold mt-1">
                    {actions.filter(a => a.status === 'triggered').length}
                  </div>
                </div>

                <div className="metric-card">
                  <div className="tiny-label">Superseded / cancelled</div>
                  <div className="font-display text-3xl font-bold mt-1">
                    {actions.filter(a => a.status === 'cancelled').length}
                  </div>
                </div>

              </div>

              <div className="flex items-center justify-between mb-3">
                <h3 className="font-bold text-[15px]">
                  Reminder history
                </h3>

                <button
                  onClick={refreshActions}
                  className="text-xs font-bold text-violet-600"
                >
                  Refresh
                </button>
              </div>

              {actions.length === 0 ? (

                <div className="rounded-2xl border border-dashed border-slate-200 p-12 text-center">
                  <Clock3 className="mx-auto text-slate-300" size={28} />
                  <p className="font-semibold mt-3">
                    No reminders yet
                  </p>
                  <p className="text-sm text-slate-500 mt-1">
                    Try “Remind me to call Rahul at 6 PM” in Assistant.
                  </p>
                </div>

              ) : (

                <div className="space-y-3">
                  {actions.map(action => (

                    <div
                      key={action.id}
                      className="action-card flex items-center gap-3"
                    >

                      <div
                        className={`w-10 h-10 rounded-xl grid place-items-center ${
                          action.status === 'scheduled'
                            ? 'bg-violet-50 text-violet-600'
                            : action.status === 'triggered'
                            ? 'bg-emerald-50 text-emerald-600'
                            : 'bg-slate-100 text-slate-400'
                        }`}
                      >
                        <Clock3 size={18} />
                      </div>

                      <div className="flex-1 min-w-0">
                        <div className="font-semibold text-sm">
                          {action.description}
                        </div>

                        <div className="text-xs text-slate-500 mt-1">
                          {new Date(action.due_at).toLocaleString()}
                          {' · '}Revision {action.revision}
                        </div>
                      </div>

                      <span className={`pill ${
                        action.status === 'scheduled'
                          ? 'bg-violet-50 text-violet-700'
                          : action.status === 'triggered'
                          ? 'bg-emerald-50 text-emerald-700'
                          : 'bg-slate-100 text-slate-500'
                      }`}>
                        {action.status}
                      </span>

                      {action.status === 'scheduled' && (
                        <button
                          className="icon-btn !w-8 !h-8"
                          onClick={() => cancelAction(action.id)}
                          title="Cancel reminder"
                        >
                          <X size={15} />
                        </button>
                      )}

                    </div>

                  ))}
                </div>

              )}

              <div className="mt-8 p-4 rounded-xl bg-amber-50 border border-amber-100 text-amber-900 text-xs leading-relaxed">
                <b>Prototype behaviour:</b> reminders are persisted
                and automatically transition to “triggered” when due.
                They are surfaced in this Action Center; this local
                prototype does not send SMS, email or operating-system
                push notifications.
              </div>

            </section>
          )}


          {/* MEMORY VAULT */}

          {view === 'memory' && (
            <section className="panel view-panel">

              <div className="flex items-start justify-between mb-7">
                <div>
                  <div className="font-display text-2xl font-bold">
                    Memory vault
                  </div>

                  <p className="text-sm text-slate-500 mt-1">
                    Persistent facts, preferences and user corrections.
                  </p>
                </div>

                <div className="pill bg-violet-50 text-violet-700">
                  <Brain size={13} />
                  Long-term context
                </div>
              </div>

              <div className="rounded-2xl border border-slate-200 p-5 mb-7">

                <h3 className="font-bold text-[15px] mb-1">
                  Add a memory
                </h3>

                <p className="text-xs text-slate-500 mb-4">
                  Store a fact that YUNO can retrieve in future conversations.
                </p>

                <div className="grid sm:grid-cols-2 gap-3">

                  <input
                    value={memoryKey}
                    onChange={event => setMemoryKey(event.target.value)}
                    placeholder="Memory key (e.g. preferred_language)"
                    className="border border-slate-200 rounded-xl px-4 py-3 text-sm outline-none focus:border-violet-400"
                  />

                  <input
                    value={memoryValue}
                    onChange={event => setMemoryValue(event.target.value)}
                    placeholder="Value (e.g. Java)"
                    className="border border-slate-200 rounded-xl px-4 py-3 text-sm outline-none focus:border-violet-400"
                  />

                </div>

                <button
                  onClick={saveMemory}
                  className="mt-3 px-4 py-2.5 rounded-xl bg-violet-600 text-white text-sm font-bold flex items-center gap-2"
                >
                  <Plus size={15} />
                  Save memory
                </button>

              </div>

              <div className="flex items-center justify-between mb-2">
                <h3 className="font-bold text-[15px]">
                  Stored information
                </h3>

                <span className="text-xs text-slate-400">
                  {memories.length} memories
                </span>
              </div>

              {memories.length === 0 ? (

                <div className="rounded-2xl border border-dashed border-slate-200 p-10 text-center text-sm text-slate-500">
                  No persistent memories yet. Tell YUNO “My name is…”
                  or “I prefer…” to save a memory.
                </div>

              ) : (

                memories.map(memory => (
                  <div className="memory-row" key={memory.id}>

                    <div>
                      <div className="font-semibold text-sm">
                        {memory.memory_key.replaceAll('_', ' ')}
                      </div>

                      <div className="text-sm text-slate-600 mt-1">
                        {memory.value}
                      </div>

                      <div className="text-[10px] text-slate-400 mt-1">
                        {memory.category}
                        {' · Updated '}
                        {new Date(memory.updated_at + 'Z').toLocaleString()}
                      </div>
                    </div>

                    <button
                      className="icon-btn !w-8 !h-8"
                      onClick={() => deleteMemory(memory.id)}
                      title="Delete memory"
                    >
                      <Trash2 size={14} />
                    </button>

                  </div>
                ))

              )}

              <div className="mt-7 p-4 bg-slate-50 rounded-xl text-xs leading-relaxed text-slate-600">
                <b>Memory policy:</b> Short-term conversation history
                is kept separately from persistent memory. Explicit
                profile statements and preferences are saved; ordinary
                temporary requests are not.
              </div>

            </section>
          )}


          {/* AI ROUTING */}

          {view === 'architecture' && (
            <section className="panel view-panel">

              <div className="font-display text-2xl font-bold">
                Hybrid inference router
              </div>

              <p className="text-sm text-slate-500 mt-1 mb-7">
                A privacy-aware routing layer chooses the best available model.
              </p>

              <div className="max-w-2xl mx-auto space-y-3">

                <div className="p-5 rounded-2xl bg-slate-50 border border-slate-200 text-center">
                  <div className="tiny-label">Input</div>
                  <div className="font-display text-lg font-bold mt-1">
                    User message + conversation context
                  </div>
                </div>

                <div className="flex justify-center">
                  <div className="h-7 w-px bg-slate-300" />
                </div>

                <div className="p-5 rounded-2xl bg-violet-50 border border-violet-100 text-center">
                  <GitBranch className="mx-auto text-violet-600" />
                  <div className="font-display text-lg font-bold mt-2">
                    Intelligent routing policy
                  </div>
                  <p className="text-xs text-violet-700 mt-1">
                    Complexity · Privacy intent · Provider availability
                  </p>
                </div>

                <div className="grid sm:grid-cols-2 gap-3">

                  <div className="p-5 rounded-2xl border border-emerald-100 bg-emerald-50/60">
                    <Cpu className="text-emerald-700" />

                    <div className="font-display text-lg font-bold mt-3">
                      Local inference
                    </div>

                    <div className="text-sm font-semibold text-emerald-800">
                      Qwen 3 8B · Ollama
                    </div>

                    <p className="text-xs text-slate-600 leading-relaxed mt-2">
                      Simple interactions and privacy-sensitive requests.
                      Data stays on the local machine.
                    </p>

                    <span className={`pill mt-3 ${
                      health?.local_model_available
                        ? 'bg-emerald-100 text-emerald-800'
                        : 'bg-amber-100 text-amber-800'
                    }`}>
                      {health?.local_model_available
                        ? 'Available'
                        : 'Not connected'}
                    </span>
                  </div>

                  <div className="p-5 rounded-2xl border border-blue-100 bg-blue-50/60">
                    <Radio className="text-blue-700" />

                    <div className="font-display text-lg font-bold mt-3">
                      Cloud inference
                    </div>

                    <div className="text-sm font-semibold text-blue-800">
                      Gemini API
                    </div>

                    <p className="text-xs text-slate-600 leading-relaxed mt-2">
                      Long, complex or reasoning-heavy requests when
                      a key is configured.
                    </p>

                    <span className={`pill mt-3 ${
                      health?.cloud_configured
                        ? 'bg-blue-100 text-blue-800'
                        : 'bg-amber-100 text-amber-800'
                    }`}>
                      {health?.cloud_configured
                        ? 'Configured'
                        : 'API key required'}
                    </span>
                  </div>

                </div>

                <div className="flex justify-center">
                  <div className="h-7 w-px bg-slate-300" />
                </div>

                <div className="p-5 rounded-2xl bg-slate-900 text-white text-center">
                  <Zap className="mx-auto text-violet-300" />

                  <div className="font-display text-lg font-bold mt-2">
                    Unified streaming response
                  </div>

                  <p className="text-xs text-slate-400 mt-1">
                    Same cancellation, history and stale-version checks
                    for both providers.
                  </p>
                </div>

              </div>

              <div className="grid md:grid-cols-3 gap-3 mt-8">

                <div className="metric-card">
                  <div className="tiny-label">Latency</div>
                  <p className="text-sm mt-2">
                    Local avoids network round trips; cloud may be
                    faster for complex reasoning depending on connectivity.
                  </p>
                </div>

                <div className="metric-card">
                  <div className="tiny-label">Cost</div>
                  <p className="text-sm mt-2">
                    Local inference has hardware and electricity costs;
                    cloud usage is API-billed.
                  </p>
                </div>

                <div className="metric-card">
                  <div className="tiny-label">Reliability & privacy</div>
                  <p className="text-sm mt-2">
                    Provider fallback occurs before the first token.
                    Private requests are routed locally by policy.
                  </p>
                </div>

              </div>

            </section>
          )}


          {/* RIGHT FIXED SYSTEM PULSE */}

          <aside className="panel side-panel">

            <div className="flex items-center justify-between">
              <div className="font-display font-bold text-[16px]">
                System pulse
              </div>

              <Activity size={17} className="text-slate-400" />
            </div>

            {/* API CONNECTION */}

            <div className="metric-card">

              <div className="flex justify-between items-center">
                <span className="tiny-label">
                  API connection
                </span>

                <span className={`pill ${
                  connected
                    ? 'bg-emerald-50 text-emerald-700'
                    : 'bg-amber-50 text-amber-700'
                }`}>
                  {connected ? 'Online' : 'Offline'}
                </span>
              </div>

              <div className="mt-3 h-1.5 rounded-full bg-slate-100 overflow-hidden">
                <div
                  className={`h-full rounded-full ${
                    connected
                      ? 'bg-emerald-500 w-full'
                      : 'bg-amber-400 w-1/3'
                  }`}
                />
              </div>

              <div className="text-xs text-slate-500 mt-2">
                WebSocket · Real-time channel
              </div>

            </div>


            {/* MODEL AVAILABILITY */}

            <div>

              <div className="flex justify-between items-center mb-3">
                <div className="font-bold text-sm">
                  Model availability
                </div>

                <span className="text-[10px] text-slate-400">
                  LIVE
                </span>
              </div>

              <div className="space-y-2">

                <div className="action-card flex items-center gap-3">

                  <div className="w-8 h-8 rounded-lg bg-emerald-50 text-emerald-600 grid place-items-center">
                    <Cpu size={16} />
                  </div>

                  <div className="flex-1">
                    <div className="text-xs font-bold">
                      Qwen 3 8B
                    </div>

                    <div className="text-[10px] text-slate-400">
                      Local · Ollama
                    </div>
                  </div>

                  <span
                    className={`w-2 h-2 rounded-full ${
                      health?.local_model_available
                        ? 'bg-emerald-500'
                        : 'bg-amber-400'
                    }`}
                  />

                </div>

                <div className="action-card flex items-center gap-3">

                  <div className="w-8 h-8 rounded-lg bg-blue-50 text-blue-600 grid place-items-center">
                    <Radio size={16} />
                  </div>

                  <div className="flex-1">
                    <div className="text-xs font-bold">
                      Gemini
                    </div>

                    <div className="text-[10px] text-slate-400">
                      Cloud API
                    </div>
                  </div>

                  <span
                    className={`w-2 h-2 rounded-full ${
                      health?.cloud_configured
                        ? 'bg-emerald-500'
                        : 'bg-amber-400'
                    }`}
                  />

                </div>

              </div>

            </div>


            {/* UPCOMING ACTIONS */}

            <div>

              <div className="font-bold text-sm mb-3">
                Upcoming actions
              </div>

              {activeActions.length === 0 ? (

                <div className="text-xs text-slate-400 p-3 rounded-xl bg-slate-50">
                  Nothing scheduled. Ask YUNO to create a reminder.
                </div>

              ) : (

                activeActions.slice(0, 3).map(action => (

                  <div
                    className="py-2 border-b border-slate-100"
                    key={action.id}
                  >

                    <div className="text-xs font-semibold">
                      {action.description}
                    </div>

                    <div className="text-[10px] text-slate-400 mt-1">
                      {new Date(action.due_at).toLocaleString()}
                    </div>

                  </div>

                ))

              )}

            </div>


            {/* SAFETY CARD */}

            <div className="mt-auto p-4 rounded-2xl bg-gradient-to-br from-[#f2efff] to-[#f5f7ff]">

              <div className="flex items-center gap-2 text-violet-700 font-bold text-xs">
                <ShieldCheck size={15} />
                Instruction safety
              </div>

              <p className="text-[11px] text-slate-600 leading-relaxed mt-2">
                Each new message advances the conversation version.
                Older generations cannot commit after a newer instruction arrives.
              </p>

            </div>

          </aside>

        </div>

      </section>

      {toast && (
        <div className="toast">
          {toast}
        </div>
      )}

    </main>
  );
}
