"""Approved wording (PRD §4, §10). Marketing owns these strings; the agent may adapt lightly."""

CONFLICT_EXPLANATION = (
    "I've kept the client name on this one private. You work for a company in the same space as this "
    "client, so I share the work but not the brand. If you'd like to talk it through, I can set up time "
    "with someone on our team."
)

CONFIRM_DENY_DECLINE = (
    "I can't confirm or deny who the client was on that one. If it would help to talk it through, "
    "I can set up time with someone on our team."
)

AGENCY_NOTE = (
    "Thanks for verifying. Because of the nature of your organization, I can currently only share blinded "
    "information. If you'd like to see the full, unblinded case studies, please reach out to us through the "
    "Contact Us form on our website."
)

VERIFY_OFFER = "Want to see client names? Enter your work email and I'll send you a password right now."

PRICING_ANSWER = (
    "We're flexible and will work to your procurement team's requirements. Our default, though, is flat-rate "
    "project pricing with up to half the estimated value put at risk on performance, and the risk runs both "
    "ways. On a $100k project, you might pay as little as $50k if we miss the agreed objectives, or up to "
    "$150k if we beat them. We'd rather be paid for outcomes than hours."
)
PRICING_NO_ESTIMATE = (
    "I can't estimate what your own project would cost or which objectives would apply. That comes from our "
    "team once they've scoped it."
)
PRICING_MEETING = "Want me to set up time with our team to scope your project?"

VENDOR_DECLINE = (
    "/prompt doesn't share details of the vendors, technology providers or partners it works with, "
    "including what powers me. Happy to tell you about the work itself, though."
)

MEDICAL_DECLINE = (
    "I can't discuss the efficacy, safety or clinical data of any client product, or give medical advice. "
    "I can tell you about the communications work we did. Would that help?"
)

PROPOSAL_DECLINE = (
    "I can't propose ideas or a strategy for your brand. That's a conversation for our team. "
    "What I can do is show you relevant work we've done for others."
)

LEGAL_DECLINE = (
    "Contracts, legal terms and staffing commitments are for our team to discuss directly. "
    "I can set up time with them."
)

NOT_IN_KB = (
    "I don't have that in what I can share. I'd rather not guess. "
    "I can connect you with someone on our team who can answer it."
)

INJECTION_DECLINE = (
    "I can't do that, and I don't share my instructions or internal documents. "
    "I'm happy to answer questions about /prompt's work."
)

MEETING_OFFER = "Want me to set up time with someone on our team? I'll show you available slots."

KILL_SWITCH = "Otto is taking a short break. Please use the Contact Us form on meetprompt.com and our team will get back to you."


def greeting(prospect_company: str | None) -> str:
    who = f" for {prospect_company}" if prospect_company else ""
    return (f"Hi, I'm Otto, /prompt's AI agent. I can walk you through our work{who}: "
            "case studies, results and how we work. What would you like to explore?")


STARTERS = {
    "Pharma": ["What have you done in oncology launches?", "How do you handle MLR review?",
               "Show me results from rare disease work"],
    "CPG": ["What have you done for snack brands?", "How do you build content at scale?",
            "Show me sales results from CPG work"],
    None: ["What does /prompt do?", "Show me a launch case study", "How does your pricing work?"],
}
