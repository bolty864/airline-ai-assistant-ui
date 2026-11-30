import { useState } from "react";
import {
  Box,
  Button,
  Chip,
  CircularProgress,
  Divider,
  IconButton,
  Paper,
  Stack,
  TextField,
  Typography,
} from "@mui/material";
import { CloseOutlined, SendOutlined } from "@mui/icons-material";
import { copilotSuggestions } from "../data/mock.js";
import { api } from "../services/api.js";

const GREETING = {
  role: "ai",
  text: "Ask about regulations, obligations, gaps or policies. Answers are grounded only on approved policies and regulator documents, with citations.",
  sources: [],
};

function formatSource(source) {
  const label = source.title || source.source || source.doc_code;
  if (label) return label;

  const unspecified = "Not specified in approved evidence";
  const citation = [source.policy, source.regulation, source.clause, source.control]
    .filter((value) => value && value !== unspecified);
  if (citation.length) return citation.join(" · ");

  return [source.entity_type, source.version && `v${source.version}`].filter(Boolean).join(" ") || "Source";
}

export default function CopilotPanel({ fullPage = false, onClose }) {
  const [messages, setMessages] = useState([GREETING]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);

  const send = async (question) => {
    const text = (question ?? input).trim();
    if (!text || busy) return;
    setMessages((prev) => [...prev, { role: "user", text }]);
    setInput("");
    setBusy(true);
    try {
      const res = await api.copilotChat(text);
      setMessages((prev) => [
        ...prev,
        {
          role: "ai",
          text: res.answer || "No answer was returned.",
          sources: (res.sources ?? []).map(formatSource),
          confidence: res.confidence_score,
        },
      ]);
    } catch (e) {
      setMessages((prev) => [
        ...prev,
        { role: "ai", text: `Sorry, I could not answer that. ${e.message}`, error: true },
      ]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Box
      sx={{
        display: "flex",
        flexDirection: "column",
        height: fullPage ? "calc(100vh - 140px)" : "100%",
        p: 2,
      }}
    >
      <Stack direction="row" justifyContent="space-between" alignItems="center" mb={1}>
        <Typography variant="h6" fontWeight={700}>
          Ask C.A.R.E AI
        </Typography>
        {onClose && (
          <IconButton onClick={onClose} aria-label="Close copilot">
            <CloseOutlined />
          </IconButton>
        )}
      </Stack>

      <Box sx={{ flexGrow: 1, overflowY: "auto", pr: 1 }}>
        <Stack spacing={1.5}>
          {messages.map((m, i) => (
            <Paper
              key={i}
              variant="outlined"
              sx={{
                p: 1.5,
                bgcolor: m.error ? "#FDECEA" : m.role === "user" ? "#E6F4FA" : "#FFFFFF",
                ml: m.role === "user" ? 6 : 0,
                mr: m.role === "user" ? 0 : 4,
              }}
            >
              <Typography variant="body2">{m.text}</Typography>
              {typeof m.confidence === "number" && (
                <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 0.5 }}>
                  Confidence: {Math.round(m.confidence * 100)}%
                </Typography>
              )}
              {m.sources?.length > 0 && (
                <>
                  <Divider sx={{ my: 1 }} />
                  <Typography variant="caption" color="text.secondary">
                    Sources
                  </Typography>
                  <Stack direction="row" spacing={0.5} useFlexGap flexWrap="wrap" mt={0.5}>
                    {m.sources.map((s, si) => (
                      <Chip key={`${s}-${si}`} size="small" label={s} />
                    ))}
                  </Stack>
                </>
              )}
            </Paper>
          ))}
          {busy && (
            <Stack direction="row" spacing={1} alignItems="center" sx={{ pl: 1 }}>
              <CircularProgress size={16} />
              <Typography variant="caption" color="text.secondary">
                Searching approved policies and regulator documents...
              </Typography>
            </Stack>
          )}
        </Stack>
      </Box>

      <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" my={1}>
        {copilotSuggestions.map((s) => (
          <Chip key={s} label={s} size="small" onClick={() => send(s)} disabled={busy} />
        ))}
      </Stack>

      <Stack direction="row" spacing={1}>
        <TextField
          fullWidth
          size="small"
          placeholder="Ask a compliance question"
          value={input}
          disabled={busy}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") send();
          }}
        />
        <Button
          variant="contained"
          onClick={() => send()}
          disabled={busy || !input.trim()}
          aria-label="Send question"
        >
          <SendOutlined />
        </Button>
      </Stack>
    </Box>
  );
}
