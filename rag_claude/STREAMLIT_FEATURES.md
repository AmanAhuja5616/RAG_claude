# 🎨 Streamlit App - Features Showcase

Visual walkthrough of the Multi-Agent RAG System web interface.

---

## 🎯 Main Interface

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                         🤖 Multi-Agent RAG System                           │
│        Claude (primary) • GPT-4o (fallback) • Tavily (search) • ChromaDB    │
└─────────────────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────┬──────────────────────────────────────┐
│                                     │                                      │
│  📝 Chat Interface                  │      ⚙️  Settings Sidebar            │
│  ─────────────────────────────       │      ──────────────────────          │
│                                     │  User ID:  [streamlit_user]         │
│  You: "What's the weather           │  Primary:  claude-3-5-sonnet         │
│       where Raghav works?"          │  Fallback: gpt-4o                   │
│                                     │                                      │
│  🤖: "Based on the employee         │  Knowledge Base                      │
│      database, Raghav works in      │  [📊 Refresh] [🔄 Ingest]           │
│      Mumbai, India. The current     │                                      │
│      weather there is..."           │  📊 Stats:                          │
│                                     │  • Documents: 1,250                  │
│  📋 Validation Details              │  • Collections: 3                    │
│  • 🟢 PASS (score: 0.92)            │                                      │
│  • 📚 Sources: 2                    │  Validation Settings                │
│  • ⏱️ 12:34:56                      │  • Threshold: 0.80                  │
│  • 🔄 0 revisions                   │  • Max Revisions: 2                  │
│                                     │  • Human Gate: ON                    │
│                                     │                                      │
│  [Type message...                ]  │  🗑️ Clear History                   │
│                                     │  📖 Example Queries                  │
│                                     │                                      │
└─────────────────────────────────────┴──────────────────────────────────────┘
```

---

## 💬 Chat Messages

### User Message
```
👤 You
What's the weather like where Raghav works?
```

### Assistant Message
```
🤖 Assistant
Based on the employee database, Raghav works in Mumbai, India. According to 
the latest Tavily search results, the current weather in Mumbai is 32°C and 
sunny with 60% humidity.

📋 Details

Validation Details ▼
    🟢 PASS | Groundedness: 92% | Hallucination Risk: 8%
    
    📚 Grounding Sources:
    • Employee Database: Raghav location confirmed as Mumbai, India
    • Tavily Search: Current weather conditions in Mumbai
    • ChromaDB: Historical weather patterns match forecast
    
    ⏱️ 12:34:56
    🔄 0 revisions
    
    Timestamp: 12:35:45
    Used Fallback Model: No
    Revisions: 0
```

---

## 📊 Validation Report Display

### PASS Verdict (Green)
```
┌────────────────────────────────────┐
│  🟢 Verdict     PASS              │
│  📊 Groundedness Score  92%        │
│  ⚠️ Hallucination Risk    8%        │
└────────────────────────────────────┘

📚 Grounding Sources
• Employee Database: Raghav location
• Tavily Search: Weather API
• ChromaDB: Context matching
```

### REVISE Verdict (Yellow)
```
┌────────────────────────────────────┐
│  🟡 Verdict     REVISE            │
│  📊 Groundedness Score  65%        │
│  ⚠️ Hallucination Risk   35%       │
└────────────────────────────────────┘

⚠️ Hallucination detected in answer
    The system will attempt to revise (1 of 2 retries)
```

### REJECT Verdict (Red)
```
┌────────────────────────────────────┐
│  🔴 Verdict     REJECT            │
│  📊 Groundedness Score  45%        │
│  ⚠️ Hallucination Risk   55%       │
└────────────────────────────────────┘

❌ High hallucination risk detected
```

---

## ⚙️ Settings Sidebar

### Configuration Panel
```
Settings
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

User ID
[streamlit_user_________]

Models
Primary: litellm/anthropic/claude-3-5-sonnet-20241022
Fallback: gpt-4o

Knowledge Base
┌──────────────┬───────────────┐
│ 📊 Refresh   │ 🔄 Ingest    │
└──────────────┴───────────────┘

Validation
Pass Threshold: 0.80
Max Revisions: 2
Human Gate: true

System Info
Total Documents: 1,250
Collections: 3
```

### Quick Actions
```
Quick Actions
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

🗑️ Clear History

📖 Example Queries

→ "What's the weather..."
→ "How many engineers..."
→ "Show me salary stats..."
→ "Who works in Tokyo?"
→ "What's the latest news?"
```

---

## 🎯 Interaction Flows

### Flow 1: Basic Query
```
User types query
    ↓ (displayed immediately)
Query sent to AppRunner
    ↓ (spinner shown)
Agent pipeline processes
    ↓
Result returned
    ↓
Display answer + validation
    ↓
Display metadata
```

### Flow 2: Multi-Turn Conversation
```
Turn 1: User → "How many engineers in Tokyo?"
        Response + validation displayed
        ↓
Turn 2: User → "What's their average salary?"
        (Uses session memory for context)
        Response + validation displayed
        ↓
Chat history maintained in sidebar
```

### Flow 3: Knowledge Base Refresh
```
User clicks [🔄 Ingest]
    ↓ (loading spinner)
Triggering ingestion pipeline
    ↓
Tavily searches for data
    ↓
ChromaDB stores embeddings
    ↓
Stats updated
    ↓
Toast notification: "Ingestion complete"
```

---

## 📱 Responsive Elements

### Mobile-Friendly
```
📱 On mobile (< 768px):
├── Chat full-width
├── Sidebar collapses
└── Touch-optimized buttons

🖥️ On desktop (> 1024px):
├── 75% chat, 25% sidebar
├── Expandable sections
└── Hover tooltips
```

---

## 🎨 Color Scheme

| Element | Color | Usage |
|---------|-------|-------|
| Primary | `#1f77d0` (Blue) | Buttons, active state |
| Success | Green | PASS verdict, checkmarks |
| Warning | Yellow | REVISE verdict, cautions |
| Error | Red | REJECT verdict, errors |
| Background | White | Main canvas |
| Secondary Background | `#f0f2f6` | Panels, sections |
| Text | `#262730` | Default text |
| Dim | Gray | Metadata, timestamps |

---

## 🔘 Button States

### Standard Button
```
[📊 Refresh Stats]  ← Idle
  (Blue background, white text)

[📊 Refreshing...]  ← Loading
  (Blue background, spinner animation)

✓ Stats fetched    ← Complete
  (Green checkmark, toast notification)
```

### Disabled State
```
[📊 Refresh Stats]  ← Disabled
  (Gray background, lighter text)
```

---

## 📋 Expandable Sections

### Example: Grounding Sources
```
📚 Grounding Sources ▼
  • Source 1: Employee database lookup
  • Source 2: Tavily weather API
  • Source 3: Historical data matching

↑ Click to collapse ↑
```

### Example: Validation Details
```
⚠️ Validation Details ▼
  
  Verdict: PASS
  Score: 0.92
  Risk: Low
  Revisions: 0
  Timestamp: 12:35:45
  
↑ Click to collapse ↑
```

---

## 💡 Example Queries Display

When user clicks "📖 Example Queries", sidebar shows:

```
Example Queries
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

→ "What's the weather like where Raghav works?"
→ "How many employees work in Engineering?"
→ "Who works in the Tokyo office?"
→ "Show me salary statistics by department"
→ "What's the latest news?"

Each line is clickable and fills the chat input
```

---

## 🔔 Notifications (Toasts)

```
✅ System initialized
   Appears top-right, auto-closes in 3s

✅ Stats updated
   Appears top-right, auto-closes in 3s

❌ Query failed: Connection timeout
   Appears top-right, requires dismiss

🔄 Running ingestion...
   Shows as spinner, stays until complete
```

---

## 📊 Message Metadata Display

Each message can show:

```
⏱️ 12:34:56              Timestamp
⚡ Used Fallback Model  (if Claude unavailable)
🔄 2 revisions          (if validation required revisions)
❌ Error occurred        (if query failed)
```

---

## 🎬 Loading States

### Initial Load
```
🚀 Initializing system...
   (Spinner on main chat area)
   (Takes 10-15 seconds)
```

### Query Processing
```
🤔 Thinking...
   (Spinner on message)
   (Takes 5-60 seconds depending on first query)
```

### Ingestion
```
🔄 Running ingestion...
   (Spinner on sidebar button)
   (Takes 30-90 seconds)
```

---

## 🎯 Temperature & Customization

In `.streamlit/config.toml`:

```toml
[theme]
primaryColor = "#1f77d0"        # Main accent
backgroundColor = "#ffffff"     # Main background
secondaryBackgroundColor = "#f0f2f6"  # Panels
textColor = "#262730"          # Text
font = "sans serif"            # Font family
```

Modify these to customize appearance.

---

## 🚀 Performance Indicators

### Hidden Performance Traces
- Timestamp of each message
- Model used (primary/fallback)
- Revision history
- Validation scores (0-1 scale)

### Visible Performance Indicators
- ⏱️ Message timestamp
- 🔄 Revision count
- ⚡ Fallback indicator
- 📊 Groundedness percentage

---

## ♿ Accessibility

- All buttons have descriptive labels
- Color is not sole indicator (uses text + icons)
- Expandable sections maintain focus
- Keyboard navigation supported
- Screen reader friendly HTML

---

## 🔒 Security & Privacy

- No data sent to external services except:
  - Claude API (queries, context)
  - OpenAI API (fallback)
  - Tavily API (web search)
- Database remains local
- Session tokens not logged
- No telemetry collected

---

## 📚 UI Component Reference

| Component | Purpose | Location |
|-----------|---------|----------|
| Chat Messages | Display Q&A | Main area |
| Input Box | User query | Bottom of main |
| Validation Report | Grounding info | Below answer |
| Settings Panel | User config | Right sidebar |
| Quick Actions | Common tasks | Bottom sidebar |
| Toast | Notifications | Top-right |
| Spinner | Loading state | Various |
| Expander | Collapsible info | Inline |

---

**Streamlit provides all UI components natively. No custom CSS needed!**
