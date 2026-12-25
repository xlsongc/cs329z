from cs329z_hw1.cardinal import CARDINAL_TOOLS, cardinal_spec
from cs329z_hw1.types import ToolSpec, LMCallable
from cs329z_hw1.data import emails_on

from ..data import email_text, load_emails
from ..pipelines.bm25 import build_index, search
from ..pipelines.email_qa import format_email as format_full_email
from ..pipelines.email_qa import answer_question 
from ..pipelines.digest import daily_digest as run_digest


EMAIL_LEN = 200  # number of characters to show in email summaries
EMAIL_TO_NUM = 3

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


def build_cardinal_tools(aux_lm) -> list[ToolSpec]:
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
        


    real = {
    "search_emails": (search_emails, "Search the email archive with BM25. Returns up to k emails with id, sender, date, subject and a short snippet."),
    "read_email": (read_email, "Read the full email with this id (body truncated at 3000 chars)."),
    "email_qa": (email_qa,"Answer the question based on the retrieved emails"),
    "daily_digest": (daily_digest, "Return the summary of a list emails from a specific date."),
    }
    specs = []
    for name in CARDINAL_TOOLS:
        if name in real:
            fn, description = real[name]
        else:
            fn, description = _not_ready(name), f"{name} is not available yet"
        
        specs.append(cardinal_spec(name, description, fn))
    return specs


