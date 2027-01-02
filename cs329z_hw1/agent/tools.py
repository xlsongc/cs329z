from cs329z_hw1.cardinal import CARDINAL_TOOLS, cardinal_spec
from cs329z_hw1.types import ToolSpec, LMCallable, SearchResult
from cs329z_hw1.data import emails_on
from cs329z_hw1.sandbox import ALLOWED_PROGRAMS, default_workspace, run_terminal as run_sandbox
from cs329z_hw1.agent.memory import read_memory, write_memory

from ..data import email_text, load_emails, load_docs
from ..pipelines.bm25 import BM25Index, build_index, search
from ..pipelines.email_qa import format_email as format_full_email
from ..pipelines.email_qa import answer_question 
from ..pipelines.digest import daily_digest as run_digest
from ..pipelines.docs import DocIndex, build_doc_index
from ..pipelines.docs import search_docs as run_search_docs, read_doc as run_read_doc
from pathlib import Path

EMAIL_LEN = 200  # number of characters to show in email summaries
EMAIL_TO_NUM = 3
STDOUT_LIMIT = 8000
STDERR_LIMIT = 800

_RUN_TERMINAL_DESCRIPTION = (
    "Run one shell command in the workspace. "
    "Use it to count, sort or compute over many emails or docs, not to look up one fact (use search_emails or search_docs for that). "
    "The workspace has emails.jsonl (one JSON object per line: id, thread_id, reply_to, from, to (a list), date like 2001-06-01T00:03:01Z, subject, body) and docs/ (Markdown files). "
    f"Allowed programs: {', '.join(ALLOWED_PROGRAMS)}. "
    "Not supported: $(...), backticks, here-documents (<<), VAR=x before a command, and programs given as a path. For Python, use python3 -c '...'. "
    "Commands have a time limit and long output is cut, so compute the answer in the command and print only the result."
)

def _not_ready(name):
    def stub(**kwargs):
        raise NotImplementedError(f"Tool {name} is not implemented yet.")
    return stub

def _format_recipients(to: list[str]) -> str:
    if len(to) <= EMAIL_TO_NUM:
        return ", ".join(to)
    shown = ", ".join(to[0:EMAIL_TO_NUM])
    return f"{shown} and {len(to) - EMAIL_TO_NUM} more"

def _snippet(body: str) -> str:
    text = " ".join(body.split())
    if len(text) <= EMAIL_LEN:
        return text
    shown = text[:EMAIL_LEN]
    return f"{shown} ({len(shown)} of {len(text)} chars shown)"

def _truncate(s: str, limit: int) -> str:
    if len(s) <= limit:
        return s
    half = limit//2
    count_n = s.count('\n')
    hint = f"\n<truncated: {count_n} lines, {len(s)} chars in total; only the first and last {half} chars are shown. To see other lines, use sed -n or print only the result.>\n"
    return s[:half] + hint + s[-half:]

def _format_doc_result(r: dict) -> str:
    return (
        f"{r['title']}\n"
        f"doc_id: {r['doc_id']}\n"
        f"line: {r['line']}\n"
        f"{r['date']}\n"
        f"{r['snippet']}"
    )
def build_cardinal_tools(aux_lm, workspace, timeout, memory_dir, user) -> list[ToolSpec]:
    index = None
    def get_index():
        nonlocal index
        if index is None:
            index = build_index([email_text(e) for e in load_emails()])
        return index

    def find_emails(query:str, k:int) -> list[dict]:
        hits = search(get_index(), query, k)
        emails = load_emails()
        return [emails[pos] for pos, score in hits]

    def search_emails(query:str, k:int = 5) -> str:
        email_list = find_emails(query, k)
        if not email_list:
            return f"No emails matched '{query}'. Try different keywords."
        email_summaries = [f"Email {i+1}:\nSubject: {email['subject']}\nEmail_id: {email['id']}\nFrom: {email['from']}\nTo: {_format_recipients(email['to'])}\nDate: {email['date']}\nContent: {_snippet(email['body'])}\n" for i, email in enumerate(email_list)]
        return "\n".join(email_summaries)

    def read_email(email_id: str) -> str:
        email = next((e for e in load_emails() if e["id"]== email_id), None)
        if email is None:
            return f"Email with id {email_id} not found."
        return format_full_email(email)

    def email_qa(question: str) -> str:
        result = answer_question(question, find_emails, aux_lm)
        if result["answer"] is None:
            return "No answer found in the emails. Try search_emails with different keywords"
        return f"Answer: {result['answer']}\nSupporting emails: {', '.join(result['support'])}"

    def daily_digest(date: str) -> str:
        return run_digest(emails_on(date), aux_lm)

    doc_index = None
    def get_doc_index() -> DocIndex:
        nonlocal doc_index
        if doc_index is None:
            doc_index = build_doc_index(load_docs())
        return doc_index
    
    def search_docs(query: str, k: int = 5) -> str:
        results = run_search_docs(get_doc_index(), query, k)
        if not results:
            return f"No docs matched '{query}'. Try different keywords."
        blocks = [_format_doc_result(r) for r in results]
        return "\n\n".join(blocks)

    def read_doc(doc_id: str, start_line: int = 1) -> str:
        w = run_read_doc(get_doc_index(), doc_id, start_line)
        header = f"{w['doc_id']} lines {w['start_line']}-{w['end_line']} of {w['total_lines']}"
        output = f"{header}\n{w['text']}"
        if w['end_line'] < w['total_lines']:
            output += f"\n\n[More below. Call read_doc with start_line={w['end_line'] + 1} to continue]"
        return output

    def save_output(output: str) -> str:
        ws = Path(workspace) if workspace is not None else default_workspace()
        n = 1
        while (ws / f"output_{n}.txt").exists(): #找一个没用过的编号
            n += 1
        name = f"output_{n}.txt"
        (ws / name).write_text(output, encoding="utf-8")
        return name

    def run_terminal(cmd: str) -> str:
        r = run_sandbox(cmd, workspace=workspace, timeout=timeout)
        reason = f"reason: {r.reason}" if r.reason else ""
        stdout = r.stdout
        if len(stdout) > STDOUT_LIMIT:
            name = save_output(stdout)
            stdout = _truncate(r.stdout, limit=STDOUT_LIMIT)
            stdout += f"\nFull output saved to {name}. To see line N: sed -n 'Np' {name}"
        text = f"stdout: {stdout}\nstderr: {_truncate(r.stderr, limit=STDERR_LIMIT)}\nexit code: {r.exit_code}\n{reason} "
        if r.exit_code != 0:
            raise RuntimeError(text)
        return text

    def remember(fact: str) -> str:
        memory_path = memory_dir/"memory.json"
        write_memory(memory_path, fact=fact)
        return f"Fact:{fact} has been written to memory."

    def recall(query: str) -> str:
        memory_path = memory_dir/"memory.json"
        curr_memory = read_memory(memory_path)
        mem_text = [mem["fact"] for mem in curr_memory]
        mem_index = build_index(mem_text)
        hits = search(mem_index, query, k=5)
        if not hits:
            return "Couldn't find relevant memory."
        mem_list = [curr_memory[pos] for pos, score in hits]
        mem_summaries = [f"Memory {i+1}:\nTime: {memory['time']}\nFact: {memory['fact']}\n" for i, memory in enumerate(mem_list)]

        note = "Most relevant first. If two memories conflict, trust the one with the later Time.\n\n"
        return note + "\n".join(mem_summaries)

    def ask_user(question: str) -> str:
        answer = user.ask(question)
        return answer




    real = {
    "search_emails": (search_emails, "Search the email archive with BM25. Returns up to k emails with id, sender, date, subject and a short snippet."),
    "read_email": (read_email, "Read the full email with this id (body truncated at 3000 chars)."),
    "email_qa": (email_qa,"Answer the question based on the retrieved emails"),
    "daily_digest": (daily_digest, "Return the summary of a list emails from a specific date."),
    "search_docs": (search_docs, "Search the company documents (policies, announcements, handbook, specs) with BM25. Returns up to k results with title, doc_id, date, line and a short snippet. A later announcement may change an older policy, so compare the dates. Snippets are short: if the answer is not in the snippet, call read_doc with the result's doc_id and line."),
    "read_doc": (read_doc, "Read a section of one company document, starting at start_line. Use the doc_id and line from search_docs. If there is more, the output says which start_line to use next."),
    "run_terminal": (run_terminal, _RUN_TERMINAL_DESCRIPTION),
    "remember": (remember, "Save one fact about the user so that later conversations can use it. Call it whenever the user mentions an important date, a deadline, their schedule, or something about themselves (such as their team or role), even if they don't ask you to remember it. Write the fact as one complete sentence that makes sense on its own. After the fact is saved, tell the user you have noted it down."),
    "recall": (recall, "Recall the current memory/fact about the porject and user, can be read when session started in the same directory.if you cannot find anythin in memory, try some alternative keywords"),
    "ask_user": (ask_user, "Use this tool when are not sure or not clear after getting the request or information from user and after using some tools checking the information and couldnt find the info, make sure ask the relevant question that is of vital importance to the task"),
    }
    specs = []
    for name in CARDINAL_TOOLS:
        if name in real:
            fn, description = real[name]
        else:
            fn, description = _not_ready(name), f"{name} is not available yet"
        
        specs.append(cardinal_spec(name, description, fn))
    return specs


