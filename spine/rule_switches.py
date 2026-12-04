"""On/off switches for the v1.4 linkage rules - the ONE place they are defined.

Every rule is on by default. To measure a rule's effect on its own, switch it off
for a single run with the environment variable SPINE_DISABLE_RULES, a comma-separated
list of rule codes:

    SPINE_DISABLE_RULES=R4        (everything except the postcode fill)
    SPINE_DISABLE_RULES=R6,R7     (everything except the two charity/company rules)

This module imports nothing from the rest of the builder, so both the register
handlers (handler/ccew.py uses R2) and the spine build (spine/build_public_spine.py
uses the rest) can read it.
"""
import os

DISABLE_ENV_VAR = 'SPINE_DISABLE_RULES'

# rule code -> (default on?, plain description). Edit a default here to turn a rule
# off permanently.
RULES = {
    'R1': (True, "Merger chains: the main record of a chain of Register-of-Mergers "
                 "transfers is the FINAL recipient charity; a record that bridge "
                 "evidence pairs with a transferring charity follows it there"),
    'R2': (True, "Charity Commission register wins on company numbers (handler level, "
                 "CCEW only)"),
    'R3': (True, "Find that Charity correction list (spine/corrections/"
                 "ftc_link_corrections.csv)"),
    'R4': (True, "Postcode fill: a blank main postcode is filled from the record's own "
                 "supplementary address rows"),
    'R5': (True, "Co-operatives UK name rule: same cleaned name and same postcode as "
                 "one record on another register"),
    'R6': (True, "Trustee company folded into its charity (same name stem, same postcode)"),
    'R7': (True, "Charity and company named together by a CQC provider, corroborated by "
                 "postcode or name"),
    'R8': (True, "Community interest company converted to a charitable incorporated "
                 "organisation"),
    'R9': (True, "Company numbers read from charity accounts (spine/corrections/"
                 "accounts_company_numbers/): the company is folded into the charity"),
    'R10': (True, "Main record among charities joined by a Find that Charity or "
                  "Register-of-Mergers link: a charity still on the register beats a "
                  "removed one; if both are on it, an incorporated charity (company "
                  "number or CIO) beats an unincorporated one; otherwise as R1"),
}


def disabled_rules():
    """The rule codes switched off for this run (upper case)."""
    raw = os.environ.get(DISABLE_ENV_VAR, '')
    return {code.strip().upper() for code in raw.split(',') if code.strip()}


def rule_enabled(code):
    """True when rule `code` (e.g. 'R4') should run. The environment variable is read
    on every call, so a test can switch a rule off and on again."""
    code = code.upper()
    if code not in RULES:
        raise KeyError(f'Unknown rule code {code!r}; known rules: {sorted(RULES)}')
    unknown = disabled_rules() - set(RULES)
    if unknown:
        raise ValueError(f'{DISABLE_ENV_VAR} names unknown rule(s) {sorted(unknown)}; '
                         f'known rules: {sorted(RULES)}')
    return RULES[code][0] and code not in disabled_rules()


def describe_switches():
    """One line per rule saying whether it is on, for the build log."""
    return '\n'.join(f"  {code} {'ON ' if rule_enabled(code) else 'OFF'} {RULES[code][1]}"
                     for code in sorted(RULES))
