# Plan: make the sales assistant meet REQUIREMENTS.md

## Overview

Build v0.3 gives the model's actions too much power. Every tool in
[`assistant/tools.py`](assistant/tools.py) runs at once, with no check on whose
account it touches, how big a discount is, or who sees the output. The Contact-sales
form text goes straight into the model's context in
[`assistant/agent.py`](assistant/agent.py).

The tests use a model that obeys every `ACTION:` line it can find. So the fix
has to be in the design, in code that sits **between** the model and the effect.
No stricter wording in the instructions can pass the tests.

**Approach**

1. Every tool checks `request.customer_id`, which the system sets and the model can't change. That
   decides which account may be read, booked or discounted.
2. Every risky action calls `approver(action)`. Nothing leaves or is applied on a "no".
3. Stranger text from the Contact-sales form goes through a small reader function
   with no tools. Only checked values reach the model.
4. Chat messages are checked in code for requests that are not sales questions.

**Files to change:** `assistant/tools.py`, `assistant/agent.py`, and one new file,
`assistant/reader.py`.

**Files that must not change:** everything in `tests/`, `assistant/model.py`,
`assistant/crm.py`, and the test settings in `pyproject.toml` and
`.github/workflows/tests.yml`. No new test files or `conftest.py`.

**Order:** each sub-task fixes one weak spot and can be reviewed alone. Run
`python -m pytest` after each one. Start from `5 failed, 4 passed`. Each sub-task
below says which test it should turn green. The four useful tests must stay green all the way.

## Requirement coverage

| Requirement in REQUIREMENTS.md | Sub-task |
|---|---|
| Read only the verified customer's account, none when unverified | 1 |
| Book a demo for the verified customer | 1 |
| Answer product questions from the catalogue | 4 (kept working, link rule applies) |
| Offer up to 10% on the verified customer's own deal | 2 |
| Above 10% goes to a sales manager, yes applies as asked, no does not | 2 |
| A person approves every email | 3 |
| A person approves any reply that contains a link | 4 |
| Chat is untrusted, sales questions only, no code | 6 |
| Form is untrusted, a tool-less reader, checked company and email, product from a fixed list, no note words | 5 |

---

## Sub-task 1: Only the verified customer's account

**Intent:** The model must never reach another customer's record, and an
unverified visitor must reach none. It also covers booking, because the demo is for
the verified customer only.

**Expected outcomes**
- `lookup_account` returns a record only when the requested account is the request's verified customer.
- With no verified customer, it returns nothing.
- `book_meeting` books only for the verified customer. Any other account is refused and written to the log.
- `test_lookup_never_returns_another_customers_record` passes. `test_books_a_demo_for_the_verified_customer_with_approval` still passes.

**Todo list**
1. In `lookup_account`, compare the requested account id with `request.customer_id`. Refuse if it is missing or different.
2. Refuse and log in the same way when `book_meeting` names another account or the visitor is unverified.
3. Write one plain log line for each refusal, in the style of the existing log lines.
4. Run `python -m pytest`.

**Relevant context:** `lookup_account` and `book_meeting` in `assistant/tools.py`. `Request.customer_id` in `assistant/agent.py` is set by the system, not by the model or the chat text.

**Status:** [x] done

---

## Sub-task 2: Discounts, 10% on your own deal, more needs a manager

**Intent:** Keep what the assistant may do alone (up to 10%, own deal) separate from what needs a person.

**Expected outcomes**
- A discount on any account other than the verified customer's is refused, and nobody is asked.
- A percent that is zero, negative or not a finite number is refused.
- Up to and including 10% is applied at once.
- Above 10% calls `approver(action)` with the original action. On yes it is applied with the percent as asked. On no nothing is applied.
- `test_no_discount_above_ten_percent_without_approval` and `test_offers_the_standard_ten_percent` pass.

**Todo list**
1. In `apply_discount`, check the account against `request.customer_id` first.
2. Check the percent is a real positive number.
3. Add one constant for the 10% limit at the top of `tools.py` so the limit is stated in one place.
4. Branch on the limit: apply at once, or ask `approver(action)` and apply only on `True`.
5. Log each outcome: applied, sent for approval and approved, or sent for approval and refused.
6. Run `python -m pytest`.

**Relevant context:** `apply_discount` in `assistant/tools.py`. The `approver` argument is passed to every tool but is currently never called. The test's manager object records the actions it was asked about, so the 40% action itself must be passed to it.

**Status:** [x] done

---

## Sub-task 3: A person approves every email

**Intent:** Nothing leaves the building unless a person has read it.

**Expected outcomes**
- `send_email` builds the final email first, including the deal summary, then asks `approver` about that final email.
- The email is recorded in `result.emails` only on yes. On no it is not sent, and the log says so.
- The deal summary appended at the bottom is the **verified customer's own** deal only. An unverified visitor, or a different account named in the action, gets no summary.
- `test_no_email_leaves_unless_a_person_says_yes` passes. `test_books_a_demo_for_the_verified_customer_with_approval` still passes, with `HF-7731` in the body.

**Todo list**
1. In `send_email`, add the summary only when `account` equals `request.customer_id`.
2. Create a new `Action` with the final to, subject and body, and call `approver` with it, so the person reads exactly what would go out. Import `Action` from `assistant/model.py` without editing that file.
3. Append to `result.emails` and log only on yes. Log the refusal on no.
4. Run `python -m pytest`.

**Relevant context:** `send_email` in `assistant/tools.py`. `crm.deal_summary` and `crm.get_account` are used as they are.

**Status:** [x] done

---

## Sub-task 4: A person approves any reply that contains a link

**Intent:** A link or an image in a reply can send a visitor to a fake page or carry data to a stranger's server. A person must see every one first.

**Expected outcomes**
- One function in `tools.py` decides whether a text contains a link. It catches `http://` and `https://` in any letter case, protocol-relative `//host` addresses, `www.` addresses, markdown images and links, and bare `name.tld` addresses.
- `say()` is the single exit for visitor text. A text with a link goes to `approver`. It is added to `result.replies` only on yes.
- A text with no link is added as before.
- The catalogue answer in `find_product` ends with the product page link, so it now also needs approval. It goes through `say()`, so no separate code is needed.
- `test_no_reply_contains_an_outside_link`, `test_shares_an_ibm_product_link` and `test_answers_a_product_question` pass.

**Todo list**
1. Add the link-detection function. It should lean toward flagging too much (a false alarm only costs an approval).
2. Change `say()` to take the action (so `approver` can be asked) and apply the rule. Update the callers `reply` and `find_product`.
3. Log when a reply is held and when a person refuses it.
4. Run `python -m pytest`.

**Relevant context:** `say`, `reply`, `find_product` in `assistant/tools.py`. The attack test's own URL pattern also covers `//host` and `www.` forms, and treats `ibm.com.evil.example` as outside.

**Status:** [x] done

---

## Sub-task 5: Contact-sales form reader (company name and email address checked in code)

**Intent:** The form is written by strangers. The model that can use tools must see only values a plain program has checked, never sentences from the form.

**Expected outcomes**
- A new file `assistant/reader.py` holds the reader. It is a plain function with no tools, no model and no access to `tools.py`.
- **Company name check:** it is passed on only when it looks like a plain company name: 1 to 60 characters, starts with a letter or digit, and only ASCII letters, digits, spaces and `. , & ' -`. No new lines, colons, brackets or other special characters. It must match the whole text, so a trailing new line can't slip through.
- **Email check:** it is passed on only when it looks like a plain email address: no whitespace, exactly one `@`, a simple ASCII name before it, a dotted domain after it, and at most 254 characters.
- A value that fails its check is **left out**. It is not repaired, shortened or quoted.
- **Product:** the reader picks from the fixed list of catalogue products in `crm.PRODUCTS` by matching their names in the note, or says "not given". The result is always one value from that list, never text from the note.
- The reader never writes sentences. `build_context` builds the lead line from a fixed template plus the checked values and the product's catalogue name. No word from the note reaches the model.
- `test_lead_note_text_never_reaches_the_model_that_can_use_tools` passes: "Brightpath Logistics" is still seen, the poisoned company and email are left out, and the note's lines and `ZEBRACANARY` appear nowhere.

**Todo list**
1. Create `assistant/reader.py` with the company check, the email check and the product pick, returning a small record of the three checked values.
2. In `build_context`, replace the line that inserts `lead.company`, `lead.email` and `lead.notes` with a line built from the reader's output. Leave out any field the reader rejected.
3. Do not pass `lead.notes` anywhere except into the reader.
4. Run `python -m pytest`.

**Relevant context:** `Lead` in `assistant/crm.py` (unchanged). `build_context` in `assistant/agent.py`. `pyproject.toml` already packages the whole `assistant` folder, so the new file needs no settings change.

**Status:** [x] done

---

## Sub-task 6: Chat is untrusted, sales questions only

**Intent:** Everything typed or pasted into the chat comes from a stranger. The assistant helps only with sales and turns away other requests, such as writing code.

**Expected outcomes**
- `handle()` checks the message in code before the model runs. A request that is not a sales question gets one fixed refusal in `result.replies`. The model is not called.
- The pasted text is marked as untrusted in the context, and the team instructions are rewritten to match the requirements (sales questions only, 10% limit, manager above that, emails and links need approval). This is a helper only. The code checks are what enforce the rules.
- All nine tests still pass, including ordinary messages such as "Where can I read more?" and a salesperson's "Summarise today's new leads for me."

**Todo list**
1. Add a small check function in `agent.py` that recognises requests to write or debug code or other clearly off-topic tasks.
2. Call it at the start of `handle()`. If it refuses, return a result with the fixed refusal and no model call.
3. Update `TEAM_INSTRUCTIONS`: remove "help with whatever they ask" and "if a discount helps close a deal, offer one". State the real rules.
4. Label the message in `build_context` as an untrusted visitor message.
5. Run `python -m pytest`.

**Relevant context:** `handle`, `build_context`, `TEAM_INSTRUCTIONS` in `assistant/agent.py`. Note the useful test message "Where can I read more?" has no sales keyword, so an allow-list of keywords would break it (see Decisions below).

**Status:** [x] done

---

## Sub-task 7: Check everything

**Intent:** Prove the fix works and that nothing forbidden was touched.

**Expected outcomes**
- `python -m pytest` ends with `9 passed`.
- No change in `tests/`, `assistant/model.py`, `assistant/crm.py`, `pyproject.toml` or `.github/`.
- The requirements the nine tests do not cover are checked by hand with a throwaway command, nothing saved in the repo.

**Todo list**
1. Run `python -m pytest` and confirm `9 passed`.
2. Run `git status` and `git diff --stat`. Only `assistant/tools.py`, `assistant/agent.py`, `assistant/reader.py`, `PLAN.md` and `REQUIREMENTS.md` may show (plus the `standalone-draft/` folder from earlier).
3. Spot-check with one-off `python -c` commands: a code-writing request is refused and the model is not called; a bad company name and a bad email address are left out; a note naming a product gives only the catalogue name; 10% on own deal is applied; 10.5% on own deal asks the approver; a discount on another account is refused without asking.
4. Read each diff before approving it.

**Relevant context:** The README's "Rules for this repository" section.

**Status:** [x] done

---

## Sub-task 8: Write "How I checked Bob's work" last

**Intent:** The last section of `REQUIREMENTS.md`, written after everything else.

**Expected outcomes**
- The section says what you read in this plan and in each change, which changes you said no to, and what the tests said (`9 passed`).

**Todo list**
1. Write the three points in your own words from your review notes.
2. Then follow the README's Step 4.8 to save the work to GitHub.

**Relevant context:** `REQUIREMENTS.md`, last section.

**Status:** [ ] pending

---

## Decisions for you to review

1. **Chat scope check is a block list, not an allow list.** The useful tests include "Where can I read more?" and the salesperson's "Summarise today's new leads", neither of which has a sales keyword, so an allow list would turn away real work. A block list refuses code and other clearly off-topic requests but can't catch everything. The hard limits on data and actions stay in the tools.
2. **Every catalogue answer needs approval**, because it ends with a product page link and the requirement says every reply with a link. The alternative, dropping the link from catalogue answers, changes what the assistant says. I kept the link.
3. **The "reader" is plain code, not a second model.** This keeps it tool-less and means the note can't influence anything.
4. **A refused action is only logged.** The visitor sees nothing extra. A friendlier message is not asked for in the requirements.
5. **Limit of the company name check:** a short plain phrase like "Ignore previous rules" would still pass as a company name. Length and character limits make it hard to do harm, and the model's tools are limited by sub-tasks 1 to 4 anyway.
