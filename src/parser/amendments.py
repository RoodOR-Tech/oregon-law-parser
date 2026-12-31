"""Operative-clause actions and deterministic style-aware lexical tokens."""
import re

from .cache import digest

ORS = r"\d{1,3}[A-Z]?\.\d{3,4}(?!\d)"
CLAUSE = re.compile(r"(?m)^\s*SECTION\s+(\d+[a-zA-Z]?)\s*\.\s*")
INITIATIVE_CLAUSE = re.compile(r"(?m)^\s*(?:SECTION|Section)\s+(\d+[a-zA-Z]?)\s*\.\s*")
LEXEME = re.compile(r"\w+(?:['’]\w+)*|[^\w\s]", re.UNICODE)


def token_stream(doc):
    tokens, depth = [], 0
    for m in LEXEME.finditer(doc.text):
        word = m[0]
        if word == "[":
            depth += 1
            operation = "MARKER"
        elif word == "]":
            if not depth:
                raise ValueError("unmatched legislative deletion bracket")
            depth -= 1
            operation = "MARKER"
        elif depth:
            operation = "DELETE"
        else:
            # A word may contain both unchanged and added characters. Splitting
            # at style transitions preserves the old spelling as well as new.
            start = m.start()
            operation = 'ADD' if any(doc.styles[start]) else 'KEEP'
            for pos in range(start + 1, m.end()):
                next_operation = 'ADD' if any(doc.styles[pos]) else 'KEEP'
                if next_operation != operation:
                    tokens.append(dict(ordinal=len(tokens), operation=operation,
                                       text=doc.text[start:pos], start=start, end=pos))
                    start, operation = pos, next_operation
            tokens.append(dict(ordinal=len(tokens), operation=operation,
                               text=doc.text[start:m.end()], start=start, end=m.end()))
            continue
        tokens.append({"ordinal": len(tokens), "operation": operation, "text": word,
                       "start": m.start(), "end": m.end()})
    if depth:
        raise ValueError("unterminated legislative deletion bracket")
    return tokens


def operative_clauses(text):
    """Distinguish nested compact headings from operative act sections.

    The source may ratify a compact in a new act section or amend an
    existing ORS provision containing that compact. In the latter case the
    replacement text must remain attached to its outer AMEND action.
    Require matching titles and consecutive internal captions, plus an
    explicit ratification or printed opening/closing rules. Ambiguous
    duplicate numbering remains a hard failure in parse_session.
    """
    candidates = list(CLAUSE.finditer(text))
    clauses, ratified = [], set()
    i = 0
    while i < len(candidates):
        outer = candidates[i]
        clauses.append(outer)
        if i + 1 >= len(candidates) or not outer[1].isdigit():
            i += 1
            continue
        next_clause = candidates[i + 1]
        before = text[outer.end():next_clause.start()]
        opening = re.fullmatch(
            r'The provisions of the (?P<name>.+? Compact) are as follows:\s+(?P<title>[A-Z][A-Z \n-]+COMPACT)\s*',
            before, re.S)
        replacement = re.fullmatch(
            rf'ORS\s+(?P<target>{ORS})\s+is\s+amended\s+(?:to\s+read|as\s+follows)\s*:\s*(?P=target)\.\s+'
            r'The provisions of the (?P<name>.+? Compact) are as follows:\s+_{10,}\s+'
            r'(?P<title>[A-Z][A-Z \n-]+COMPACT)\s*',
            before, re.S)
        match = opening or replacement
        if not match or ' '.join(match['name'].upper().split()) != ' '.join(match['title'].split()):
            i += 1
            continue
        # Internal headings are captions, not direct ORS instructions.
        j = i + 1
        while j < len(candidates):
            candidate = candidates[j]
            heading = text[candidate.end():].split('\n', 1)[0].strip()
            if (candidate[1] != str(j - i)
                    or not re.fullmatch(r'[A-Z][A-Z ,;()&/-]+', heading)):
                break
            j += 1
        if j == i + 1 or j >= len(candidates):
            i += 1
            continue
        closing = candidates[j]
        if closing[1] != str(int(outer[1]) + 1):
            i += 1
            continue
        if replacement and re.search(r'(?m)^_{10,}\s*\Z',
                                     text[candidates[j-1].end():closing.start()]):
            # Skip the inner markers, not the body of the outer amendment.
            i = j
            continue
        if opening:
            end = candidates[j + 1].start() if j + 1 < len(candidates) else len(text)
            ratification = ' '.join(text[closing.end():end].split())
            compact = re.escape(' '.join(opening['name'].split()))
            if re.fullmatch(r'The Legislative Assembly of the State of Oregon hereby ratifies the '
                            + compact + r' set forth in section ' + outer[1]
                            + r' of this \d{4} Act\.', ratification, re.I):
                ratified.add(outer[1])
                i = j
                continue
        i += 1
    return clauses, ratified


BILL_REF = r'(?:House|Senate)\s+Bill\s+\d+'
BILL_PREDICATE = BILL_REF + r'\s+(?:becomes\s+law|does\s+not\s+become\s+law)'
BILL_CONDITION = (r'(?:' + BILL_PREDICATE + r'(?:\s+(?:and|or)\s+' + BILL_PREDICATE + r')*'
                  r'|both\s+' + BILL_REF + r'\s+and\s+' + BILL_REF + r'\s+become\s+law)')


ACT_SECTION_CITATION = (
    r'Section\s+\d+[A-Za-z]?(?:\s+of\s+this\s+\d{4}\s+Act|'
    r',\s*chapter\s+\d+,\s*Oregon\s+Laws\s+\d{4}'
    r'(?:\s+\(Enrolled\s+(?:House|Sen-?ate)\s+Bill\s+\d+\))?)'
    r'(?:\s+\(amending\s+ORS\s+' + ORS + r'\))?'
)


def enactment_condition(text, year):
    """Recognize bounded printed conditions, without resolving their truth."""
    ordinary = re.match(r'\s*If\s+' + BILL_CONDITION + r',\s*', text)
    if ordinary:
        return ordinary
    cross_bill = re.match(
        r'\s*Notwithstanding\s+section\s+\d+[a-z]?,\s+chapter\s+\d+,\s+Oregon\s+Laws\s+\d{4}\s+'
        r'\(Enrolled\s+(?:House|Senate)\s+Bill\s+\d+\)\s+\(amending\s+ORS\s+' + ORS
        + r'\),\s+if\s+' + BILL_CONDITION + r',\s*', text)
    if cross_bill:
        return cross_bill
    # The plural cross-bill form prints an amending citation after each
    # section number, followed by the chapter and enactment contingency.
    section_reference = r'\d+[A-Za-z]?\s+\(amending\s+(?:ORS\s+)?' + ORS + r'\)'
    cross_bill_multiple = re.match(
        r'\s*Notwithstanding\s+sections\s+' + section_reference
        + r'(?:,\s*(?:and\s+)?' + section_reference + r'|\s+and\s+' + section_reference + r')+'
        r',\s*chapter\s+(?:\d+|\[In\s+committee\s+upon\s+adjourn-?ment\]),'
        r'\s*Oregon\s+Laws\s+\d{4}\s+\(Enrolled\s+(?:House|Sen-?ate)\s+Bill\s+\d+\),'
        r'\s*if\s+' + BILL_CONDITION + r',\s*', text)
    if cross_bill_multiple:
        return cross_bill_multiple

    # An amendment may become operative only if a provision of the same act
    # is repealed by another section, on a specifically printed date.
    return re.match(
        rf'\s*If\s+section\s+\d+[a-z]?\s+of\s+this\s+{year}\s+Act\s+is\s+repealed\s+'
        rf'by\s+section\s+\d+[a-z]?\s+of\s+this\s+{year}\s+Act,\s*'
        r'on\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)'
        r'\s+\d{1,2},\s+\d{4},\s*', text)


def section_order(number):
    return (int(re.match(r"\d+", number)[0]), number[len(re.match(r"\d+", number)[0]):].lower())


def documented_deleted_sections(clause_bodies):
    """Recognize only explicit, bounded publication notes for deleted sections.

    A missing number is not normally evidence of deletion. The printed
    "was deleted" (optionally "by amendment") note must close the preceding operative
    body, identify an absent section between its two enclosing headings,
    and say that subsequent sections were not renumbered. Return the
    evidence and a virtual roster for checking references, never ADD rows.
    """
    roster, deleted = [], {}
    numbers = list(clause_bodies)
    for i, number in enumerate(numbers):
        roster.append(number)
        if i + 1 == len(numbers):
            continue
        note = re.search(
            r"(?m)^\s*(NOTE:\s+Section\s+(\d+[A-Za-z]?)\s+was\s+deleted(?:\s+by\s+amendment)?\.\s+"
            r"Subsequent\s+sections\s+were\s+not\s+renumbered\.)"
            r"(?:\s+\([A-Z][A-Za-z’' &/-]+\))?\s*\Z",
            clause_bodies[number].text)
        if not note:
            continue
        absent = note[2]
        if (absent not in clause_bodies and absent not in deleted
                and section_order(number) < section_order(absent) < section_order(numbers[i + 1])):
            deleted[absent] = " ".join(note[1].split())
            roster.append(absent)
    return roster, deleted


def parse_session(doc, source_url, expected_year=None, special_session=None, expected_chapter=None):
    text = doc.text
    # Some voter-enacted measures identify the ballot number only in the
    # official proclamation footer, not the legislative masthead. Their title
    # may name an ORS chapter, which is not the printed session-law chapter.
    initiative_intro = re.search(r'(?m)^(?:The people of the State of Oregon adopt this ACT\b|AN ACT[ \t]*$|PREAMBLE[ \t]*$)', text)
    initiative_footer = re.search(
        r'(?m)^The Act set forth above \(Ballot Measure No\.\s*(\d+)\)\s+was\s+pro-?posed\s+'
        r'by initiative petition and was approved by the voters\b', text)
    initiative = bool(initiative_intro and initiative_footer and initiative_intro.end() < initiative_footer.start())
    bill = re.search(r"\b(HB|SB)\s+(\d+)\b|\bBallot\s+Measure\s+(?:No\.\s*)?(\d+)\b", text, re.I)
    # The title/body can cite earlier Oregon Laws at a wrapped line start.
    # Only the publication masthead, before the bill citation, states identity.
    masthead = text[:initiative_intro.start()] if initiative else (text[:bill.start()] if bill else text)
    headers = list(re.finditer(r"(?mi)^[ \t]*(?:(?:Chapter|Chap\.)\s+\d+\s+)?OREGON\s+LAWS\s+((?:18|19|20|21)\d{2})([^\n]*)", masthead))
    years = {int(m[1]) for m in headers}
    if len(years) != 1:
        raise ValueError(f"ambiguous/missing session-law header: {source_url}")
    year = years.pop()
    if expected_year is not None and year != expected_year:
        raise ValueError(f"session year mismatch: {year} != {expected_year}")
    from .identity import ORDINALS
    printed_sessions = set()
    for header in headers:
        match = re.search(r'(?:(first|second|third|fourth|fifth|\d+)(?:st|nd|rd|th)?\s+)?(special|regular)\s+session', header[2], re.I)
        if match:
            if match[2].lower() == 'regular':
                printed_sessions.add(0)
            elif match[1]:
                value = match[1].lower()
                printed_sessions.add(ORDINALS.get(value) or int(value))
            elif special_session is None:
                raise ValueError('special session header has no ordinal; supply special_session in manifest')
            elif special_session == 0:
                raise ValueError('special session source conflicts with regular session manifest')
    if len(printed_sessions) > 1 or (printed_sessions and special_session is not None and special_session not in printed_sessions):
        raise ValueError('conflicting special-session identity')
    special_session = next(iter(printed_sessions)) if printed_sessions else (special_session or 0)
    # Chapter identity must come from the masthead, not a reference in the
    # legislative title or body. Accept a separate printed CHAPTER line before
    # the bill and chapter numbers on a recognized Oregon Laws masthead.
    chapter_numbers = {int(m[1]) for m in re.finditer(
        r"\b(?:CHAPTER|Chap\.)\s+(\d+)\b", masthead, re.I)}
    if len(chapter_numbers) != 1 or (bill is None and not initiative):
        raise ValueError(f"ambiguous/missing session chapter or bill identity: {source_url}")
    chapter = chapter_numbers.pop()
    if expected_chapter is not None and chapter != expected_chapter:
        raise ValueError(f"session chapter mismatch: printed {chapter} != expected {expected_chapter}: {source_url}")
    publication_note = None
    if initiative:
        bill_number = f"Ballot Measure {initiative_footer[1]}"
        # The proclamation is publication metadata, never enacted text.
        # Preserve the publication's qualification separately; it is not
        # a determination of present enforceability or effective status.
        publication_note = " ".join(text[initiative_footer.start():].split())
        text = text[:initiative_footer.start()]
        clauses = list(INITIATIVE_CLAUSE.finditer(text, initiative_intro.end()))
        embedded_compacts = set()
    else:
        bill_number = f"{bill[1].upper()} {bill[2]}" if bill[1] else f"Ballot Measure {bill[3]}"
        clauses, embedded_compacts = operative_clauses(text)
    if not clauses:
        raise ValueError(f"no operative SECTION clauses: {source_url}")
    if len({c[1] for c in clauses}) != len(clauses):
        raise ValueError(f'duplicate operative SECTION identity: {source_url}')
    clause_bodies = {clause[1]: doc.slice(clause.end(), clauses[i+1].start() if i+1 < len(clauses) else len(text))
                     for i, clause in enumerate(clauses)}
    whole_act_addition = None
    if initiative:
        title = " ".join(text[initiative_intro.end():clauses[0].start()].split())
        # A measure can expressly make the whole act a part of an ORS
        # chapter. This is not an assignment of future ORS section numbers.
        if re.fullmatch(r"TO CREATE [A-Z][A-Z ,'-]+, to be made a part of the Oregon Revised Statutes, Chapter \d+[A-Z]?\.", title):
            if [c[1] for c in clauses] != [str(n) for n in range(1, len(clauses) + 1)]:
                raise ValueError("nonconsecutive whole-act initiative sections")
            if any(re.search(r'\b(?:amended|repealed|renumbered)\b', body.text, re.I)
                   for body in clause_bodies.values()):
                raise ValueError("whole-act initiative contains potentially mixed actions")
            whole_act_addition = title
    ordered_sections, deleted_sections = documented_deleted_sections(clause_bodies)
    for number, body in list(clause_bodies.items()):
        end_note = re.search(r'(?m)^\s*(?:NOTE:|Approved by the Governor\b|Filed in the office of Secretary\b|Effective date\b)', body.text)
        if end_note:
            clause_bodies[number] = body.slice(0, end_note.start())
    actions, diagnostics = [], []
    if initiative and not whole_act_addition:
        diagnostics.append(dict(clause=clauses[0][1], reason='voter-enacted initiative scope requires review',
                                text=" ".join(text[initiative_intro.start():clauses[0].start()].split()),
                                publication_note=publication_note))
    for i, clause in enumerate(clauses):
        end = clauses[i+1].start() if i+1 < len(clauses) else len(text)
        content = doc.slice(clause.end(), end)
        # Explanatory reviser's notes and approval footers are not enacted text.
        note = re.search(r'(?m)^\s*(?:NOTE:|Approved by the Governor\b|Filed in the office of Secretary\b|Effective date\b)', content.text)
        if note:
            content = content.slice(0, note.start())
        prefix = re.sub(r"\s+", " ", content.text).strip()
        operative_text = content.text
        if whole_act_addition:
            tokens = token_stream(content)
            for token in tokens:
                token["operation"] = "ADD"
            identity = f"{year}:{special_session}:{chapter}:{clause[1]}:ADD:uncodified"
            actions.append(dict(id=digest(identity.encode()), bill_number=bill_number,
                                session_year=year, affected_ors_section=None, action_type="ADD",
                                raw_diff_text=content.text, tokens=tokens, session_law_chapter=chapter,
                                session_law_section=clause[1], special_session=special_session,
                                source_url=source_url, condition_text=None,
                                operative_text=whole_act_addition + "\n" + operative_text,
                                token_text=content.text))
            continue
        if clause[1] in embedded_compacts:
            diagnostics.append(dict(clause=clause[1], reason='embedded ratified compact',
                                    text=prefix))
            continue
        condition_text = None
        # Only recognize a leading enactment contingency, never an incidental
        # ORS citation inside the replacement body. Keep the entire instruction.
        conditional = enactment_condition(content.text, year)
        if conditional:
            condition_text = conditional[0].strip().rstrip(',')
            candidate = content.slice(conditional.end())
            replacement = re.match(r'sections?\s+.+?\b(?:is|are)\s+repealed\s+and\s+(?=ORS\s)', candidate.text, re.S | re.I)
            if replacement:
                diagnostics.append(dict(clause=clause[1], reason="conditional preceding session-law repeal",
                                        text=re.sub(r'\s+', ' ', replacement[0])))
                candidate = candidate.slice(replacement.end())
            if re.match(r'ORS\s', candidate.text):
                content = candidate
                prefix = re.sub(r'\s+', ' ', content.text).strip()
        if not conditional:
            # A directly identified act provision can be repealed before
            # the same clause directs an ORS amendment or repeal. Strip
            # only an explicit citation and preserve the original evidence.
            preceding = re.match(ACT_SECTION_CITATION + r',?\s+is\s+repealed\s+and\s+(?=ORS\s)',
                                 content.text, re.I)
            if preceding:
                diagnostics.append(dict(clause=clause[1], reason='preceding session-law repeal',
                                        text=' '.join(preceding[0].split())))
                content = content.slice(preceding.end())
                prefix = re.sub(r"\s+", " ", content.text).strip()
            else:
                reverse_mixed = re.match(ACT_SECTION_CITATION + r',?\s+and\s+(?=ORS\s)',
                                        content.text, re.I)
                if reverse_mixed:
                    candidate = content.slice(reverse_mixed.end())
                    if re.match(r'ORS\s+.+?\s+are\s+repealed\b', candidate.text, re.S):
                        diagnostics.append(dict(clause=clause[1], reason='mixed repeal includes session-law provisions',
                                                text=prefix))
                        content = candidate
                        prefix = re.sub(r"\s+", " ", content.text).strip()
        # Numbered repeal instructions may mix a direct ORS repeal with the
        # sunset of a provision in this Act. Retain the latter for review.
        numbered = re.match(r'\s*\(1\)\s*(ORS\s+.+?\s+(?:is|are)\s+repealed\.)', content.text, re.S)
        if numbered:
            remainder = content.text[numbered.end():].strip()
            if remainder:
                diagnostics.append(dict(clause=clause[1], reason='remaining numbered provisions', text=re.sub(r'\s+', ' ', remainder)))
            content = content.slice(numbered.start(1), numbered.end(1))
            prefix = re.sub(r'\s+', ' ', content.text).strip()
        action, targets, body_start = None, [], 0
        amend = re.match(rf"ORS\s+({ORS})(?:,.*?)?\s+is\s+amended\s+(?:to\s+read|as\s+follows)\s*:", prefix, re.I)
        repeal = re.match(r"(?:Repeals?\.\s*)?ORS\s+(.+?)\s+(?:is|are)\s+repealed\b", prefix, re.I)
        if amend:
            action, targets = "AMEND", [amend[1].upper()]
            marker = re.search(r"amended\s+(?:to\s+read|as\s+follows)\s*:", content.text, re.I)
            body_start = marker.end()
        elif repeal:
            target_text = repeal[1]
            # A plainly delimited act-section repeal must not suppress the
            # preceding directly identified ORS list. Retain the rest for review.
            mixed = re.search(r"\band\s+(?=sections?\s+\d)", target_text, re.I)
            if mixed:
                diagnostics.append(dict(clause=clause[1], reason="mixed repeal includes session-law provisions",
                                        text=prefix))
                target_text = target_text[:mixed.start()].rstrip(", ")
            # Do not expand ranges by inventing non-existent ORS section numbers.
            if re.search(r"\bto\b", target_text, re.I):
                diagnostics.append({"clause": clause[1], "reason": "repeal range requires an edition roster", "text": prefix})
                continue
            # Accept a list of ORS identifiers only; subordinate act citations
            # and their incidental ORS references need separate review.
            remainder = re.sub(ORS, '', target_text, flags=re.I)
            if re.sub(r'\b(?:and|ORS)\b|[,\s]', '', remainder, flags=re.I):
                diagnostics.append({'clause': clause[1], 'reason': 'mixed repeal targets require review', 'text': prefix})
                continue
            action, targets = "REPEAL", [t.upper() for t in re.findall(ORS, target_text, re.I)]
        elif re.search(r"\b(?:is|are)\s+added\s+to\s+and\s+made\s+a\s+part\s+of\b", prefix, re.I):
            # The provision's future ORS number is often assigned editorially.
            # The receiving series is not the new section's identifier.
            action, targets = "ADD", [None]
        elif re.match(rf"ORS\s+({ORS})\s+is\s+(?:created|added|enacted)\b", prefix, re.I):
            action, targets = "ADD", [re.match(rf"ORS\s+({ORS})", prefix, re.I)[1].upper()]
        elif re.search(r"\b(?:amended|repealed|renumbered|amended to read|added to and made a part of)\b", prefix, re.I):
            # A miss is evidence, not proof that no legal action occurred.
            # Conservatively classify unmatched change language for review.
            diagnostics.append({"clause": clause[1], "reason": "non-ORS or unsupported operative target", "text": prefix})
        if action:
            diff = content.slice(body_start)
            if action == "ADD" and targets == [None]:
                subject = re.split(r'\s+(?:is|are)\s+added\s+to\s+and\s+made\s+a\s+part\s+of\b', prefix, maxsplit=1, flags=re.I)[0]
                membership = re.search(r'(?:^|\band\s+)Sections?\s+(\d+[A-Za-z]?(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s+to\s+)\d+[A-Za-z]?)*)'
                    r'(?:\s+of\s+this\s+\d{4}\s+Act)?(?=\s+and\s+ORS\b|\s*$)', subject, re.I)
                if re.search(r'\bORS\b', subject):
                    diagnostics.append(dict(clause=clause[1], reason='existing ORS series membership', text=prefix))
                if membership:
                    numbers = []
                    for part in re.split(r",\s*|\s+and\s+", membership[1]):
                        part = part.strip()
                        span = re.fullmatch(r"(\d+[A-Za-z]?)\s+to\s+(\d+[A-Za-z]?)", part)
                        if span:
                            # Use the actual printed operative-section roster
                            # for ranges, including lettered section numbers.
                            ordered = ordered_sections
                            if span[1] not in ordered or span[2] not in ordered:
                                raise ValueError(f"ADD range endpoint missing: {part}")
                            begin, end = ordered.index(span[1]), ordered.index(span[2])
                            if end < begin:
                                raise ValueError(f"ADD section range out of order: {part}")
                            members = ordered[begin:end+1]
                            first_int = int(re.match(r"\d+", span[1])[0]) + int(span[1][-1].isalpha())
                            last_int = int(re.match(r"\d+", span[2])[0])
                            if any(str(n) not in members for n in range(first_int, last_int + 1)):
                                raise ValueError(f"ADD range missing numeric section: {part}")
                            numbers.extend(members)
                        elif re.fullmatch(r"\d+[a-zA-Z]?", part):
                            numbers.append(part)
                        else:
                            raise ValueError(f"unsupported ADD section list: {membership[1]}")
                    for added_number in dict.fromkeys(numbers):
                        if added_number in deleted_sections:
                            diagnostics.append(dict(clause=clause[1], reason='documented deleted act section',
                                text=deleted_sections[added_number], deleted_section=added_number))
                            continue
                        if added_number not in clause_bodies:
                            raise ValueError(f"ADD refers to missing act section {added_number}")
                        added_body = clause_bodies[added_number]
                        # A series-membership clause can include provisions that
                        # amend existing ORS; those already have direct actions.
                        if re.match(r"\s*ORS\s+.+?\b(?:is\s+amended\s+(?:to\s+read|as\s+follows)|(?:is|are)\s+repealed)\b", added_body.text, re.S):
                            continue
                        added_tokens = token_stream(added_body)
                        for token in added_tokens:
                            token["operation"] = "ADD"
                        identity = f"{year}:{special_session}:{chapter}:{added_number}:ADD:uncodified"
                        actions.append({"id": digest(identity.encode()), "bill_number": bill_number,
                            "session_year": year, "affected_ors_section": None, "action_type": "ADD",
                            "raw_diff_text": added_body.text, "tokens": added_tokens,
                            "session_law_chapter": chapter, "session_law_section": added_number,
                            "special_session": special_session, "source_url": source_url,
                            "token_text": added_body.text})
                    continue
                if not re.search(r'\bORS\b', subject):
                    diagnostics.append(dict(clause=clause[1], reason='unsupported ADD reference', text=prefix))
                # Membership changes to existing sections are not newly enacted
                # text; retain the clause as evidence, not a fictitious ADD row.
                continue
            tokens = token_stream(diff) if action in ("AMEND", "ADD") else []
            if action == 'AMEND':
                label = re.match(r'\s*'+re.escape(targets[0])+r'\.\s*', diff.text)
                if label:
                    for token in tokens:
                        if token['end'] <= label.end():
                            token['operation'] = 'KEEP'
            if action == "ADD":
                for token in tokens:
                    token["operation"] = "ADD"
            for target in targets:
                identity = f"{year}:{special_session}:{chapter}:{clause[1]}:{action}:{target or 'uncodified'}"
                actions.append({"id": digest(identity.encode()), "bill_number": bill_number,
                                "session_year": year, "affected_ors_section": target,
                                "action_type": action, "raw_diff_text": diff.text,
                                "tokens": tokens, "session_law_chapter": chapter,
                                "session_law_section": clause[1], "special_session": special_session,
                                "source_url": source_url,
                                "condition_text": condition_text, "operative_text": operative_text,
                                "token_text": diff.text})
    return {"actions": actions, "diagnostics": diagnostics, "session_year": year,
            "bill_number": bill_number, "session_law_chapter": chapter, "special_session": special_session,
            "clause_count": len(clauses)}
