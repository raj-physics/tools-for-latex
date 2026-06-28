#!/usr/bin/env python3
"""
define_acronym.py

Introduce one or more acronyms into a (LaTeX) file:

  * At the FIRST appearance of the full form (outside of titles) it expands to
        Full Form (ACR)
  * Every later appearance is replaced by the bare acronym  ACR
  * Occurrences inside section / chapter / subsection (etc.) titles are left
    untouched -- the full form is kept there.
  * Plurals are handled:   Black Holes -> BHs
  * Both upper- and lower-case first letters are matched and the matched
    casing is preserved in the first (defining) occurrence:
        Black Hole  -> Black Hole (BH)
        black hole  -> black hole (BH)

Multiple acronyms can be given at once; longer full forms are processed first
so that nested phrases ("black hole" vs "black hole binary") behave correctly.

Usage:
    # one acronym
    python define_acronym.py chapter.tex -p BH "black hole"

    # several acronyms in one pass
    python define_acronym.py chapter.tex -p BH "black hole" -p NS "neutron star" \
                                         -p EFT "effective field theory"

    # or read the pairs from a file (one 'ACR = full form' per line)
    python define_acronym.py chapter.tex -f acronyms.txt --in-place

By default the result is printed to stdout; use --in-place to overwrite the
file (a .bak copy is kept).
"""

import argparse
import re
import sys


# LaTeX commands whose braced argument is a "title" and must be skipped.
TITLE_COMMANDS = [
    "part",
    "chapter",
    "mychapter",          # custom heading used in this thesis
    "section",
    "subsection",
    "subsubsection",
    "paragraph",
    "subparagraph",
    "title",
    "caption",
    "startnonindexedchapter",
    "startnotationchapter",
]


def find_protected_spans(text):
    """Return a list of (start, end) char ranges that must NOT be touched.

    These cover the braced argument of every title-like command, e.g. the
    `...` in \\section{...}, including balanced nested braces.
    """
    spans = []
    cmd_alt = "|".join(re.escape(c) for c in TITLE_COMMANDS)
    # match  \cmd  optional *  optional [opt]  then the opening {
    header = re.compile(r"\\(?:" + cmd_alt + r")\*?\s*(?:\[[^\]]*\])?\s*\{")
    for m in header.finditer(text):
        brace_open = m.end() - 1          # index of the '{'
        depth = 0
        i = brace_open
        n = len(text)
        while i < n:
            c = text[i]
            if c == "\\":                  # skip escaped char (e.g. \{ \} )
                i += 2
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    spans.append((m.start(), i + 1))
                    break
            i += 1
    return spans


def in_protected(pos, spans):
    return any(s <= pos < e for s, e in spans)


def build_pattern(full_form):
    """Regex matching the full form, optional trailing plural 's',
    case-insensitively, on word boundaries.

    Internal whitespace in the full form is allowed to be any run of
    whitespace so that line breaks between words still match.
    """
    words = full_form.split()
    body = r"\s+".join(re.escape(w) for w in words)
    # \b at the start; capture the phrase and an optional plural 's'
    return re.compile(r"\b(" + body + r")(s|S)?\b", re.IGNORECASE)


def transform(text, acronym, full_form):
    spans = find_protected_spans(text)
    pattern = build_pattern(full_form)

    # look-ahead used to leave "full form (ACR)" occurrences untouched.
    # An optional digit prefix also matches order-style annotations such as
    # "post-Newtonian (0PN)" / "(5PN)" so those are left fully intact.
    follow_acr = re.compile(r"\s*\(\d*" + re.escape(acronym) + r"s?\)")

    out = []
    last = 0
    defined = False
    n_changes = 0

    for m in pattern.finditer(text):
        if in_protected(m.start(), spans):
            continue

        # already written as "full form (ACR)" -> that IS the definition;
        # leave it exactly as-is and treat the acronym as defined from here.
        if follow_acr.match(text, m.end()):
            defined = True
            continue

        matched_phrase = m.group(1)        # the full form as it appears
        is_plural = m.group(2) is not None
        acr = acronym + ("s" if is_plural else "")

        if not defined:
            # keep the matched text (preserves its casing) and append acronym
            replacement = f"{matched_phrase}{m.group(2) or ''} ({acr})"
            defined = True
        else:
            replacement = acr

        out.append(text[last:m.start()])
        out.append(replacement)
        last = m.end()
        n_changes += 1

    out.append(text[last:])
    return "".join(out), defined, n_changes


def apply_pairs(text, pairs):
    """Apply a list of (acronym, full_form) pairs to `text`.

    Longer full forms are processed first so that a phrase that is a substring
    of another (e.g. "black hole" vs "black hole binary") is handled correctly.
    Returns (new_text, stats) where stats maps acronym -> n_changes.
    """
    # longest full form first; stable for equal lengths
    ordered = sorted(pairs, key=lambda p: len(p[1]), reverse=True)
    stats = {}
    for acronym, full_form in ordered:
        text, defined, n = transform(text, acronym, full_form)
        stats[acronym] = n
        if n == 0 and not defined:
            sys.stderr.write(
                f'warning: "{full_form}" not found outside titles; nothing changed.\n'
            )
    return text, stats


def parse_pairs_file(path):
    """Read acronym/full-form pairs from a file.

    Each non-empty, non-comment (#) line holds one pair; the acronym and the
    full form are separated by the first '=', ':' or ',' (or, failing those,
    the first run of whitespace):
        BH  = black hole
        NS  : neutron star
        EFT , effective field theory
    """
    pairs = []
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            for sep in ("=", ":", ","):
                if sep in line:
                    acr, full = line.split(sep, 1)
                    break
            else:
                acr, _, full = line.partition(" ") if " " in line else (line, "", "")
                if "\t" in line:
                    acr, _, full = line.partition("\t")
            acr, full = acr.strip(), full.strip()
            if acr and full:
                pairs.append((acr, full))
    return pairs


def main(argv=None):
    p = argparse.ArgumentParser(
        description="Define one or more acronyms at first use in a file."
    )
    p.add_argument("file", help="the file to process")
    p.add_argument("-p", "--pair", nargs=2, action="append", default=[],
                   metavar=("ACRONYM", "FULL_FORM"),
                   help='an acronym + singular full form, e.g. -p BH "black hole"'
                        " (repeatable)")
    p.add_argument("-f", "--pairs-file",
                   help="file with one 'ACR = full form' pair per line")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--in-place", action="store_true",
                   help="overwrite the file (keeps a .bak backup)")
    g.add_argument("--dry-run", action="store_true",
                   help="print the result to stdout without writing the file")
    args = p.parse_args(argv)

    pairs = [tuple(pr) for pr in args.pair]
    if args.pairs_file:
        pairs.extend(parse_pairs_file(args.pairs_file))
    if not pairs:
        p.error("no acronyms given; use --pair and/or --pairs-file")

    with open(args.file, "r", encoding="utf-8") as f:
        text = f.read()

    new_text, stats = apply_pairs(text, pairs)

    for acr, n in stats.items():
        sys.stderr.write(f"{acr}: {n} replacement(s)\n")

    if args.dry_run or not args.in_place:
        sys.stdout.write(new_text)
        return

    with open(args.file + ".bak", "w", encoding="utf-8") as f:
        f.write(text)
    with open(args.file, "w", encoding="utf-8") as f:
        f.write(new_text)
    sys.stderr.write(f"wrote {args.file} (backup at {args.file}.bak)\n")


if __name__ == "__main__":
    main()
