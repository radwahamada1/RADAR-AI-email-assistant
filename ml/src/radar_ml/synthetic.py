"""Deterministic synthetic email generator (training aid only, never used to claim real-world
performance).

Every email is fictional: invented people and companies, reserved domains (example.com, .test).
Families define a label set plus several subject and body templates. Whole *body templates* are
held out for validation and test, so evaluation measures generalisation to unseen phrasing, not
memorised templates. Shortcut traps are included on purpose: transactional mail with unsubscribe
links, promotions that mention jobs or events, newsletters about travel, etc.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

from radar_ml.taxonomy import Label as L

FIRST = [
    "Ada",
    "Grace",
    "Alan",
    "Priya",
    "Mateo",
    "Lena",
    "Omar",
    "Yuki",
    "Sofia",
    "Kwame",
    "Noah",
    "Amara",
    "Jonas",
    "Mei",
    "Elena",
    "Tariq",
    "Hana",
    "Lucas",
    "Zara",
    "Ibrahim",
]
LAST = [
    "Hopper",
    "Raman",
    "Silva",
    "Novak",
    "Haddad",
    "Tanaka",
    "Okafor",
    "Berg",
    "Costa",
    "Mensah",
    "Kim",
    "Duarte",
    "Fischer",
    "Rossi",
    "Nair",
    "Lindqvist",
]
COMPANIES = [
    "Northwind",
    "Contoso",
    "Fabrikam",
    "Tailspin",
    "Litware",
    "Adatum",
    "Wingtip",
    "Proseware",
    "Woodgrove",
    "Lucerne",
    "Coho",
    "Alpine Ski House",
    "Blue Yonder",
    "Margie's Travel",
    "Trey Research",
    "Humongous Insurance",
]
ROLES = [
    "Backend Engineer",
    "Data Analyst",
    "Product Designer",
    "ML Engineer",
    "Marketing Intern",
    "Frontend Developer",
    "Project Manager",
    "Research Assistant",
    "DevOps Engineer",
]
CITIES = ["Lisbon", "Berlin", "Nairobi", "Tokyo", "Toronto", "Cairo", "Madrid", "Seoul", "Oslo"]
DAYS = [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "next week",
    "tomorrow",
    "December 5",
    "Jan 18",
    "the 14th",
]
TIMES = ["9:00", "10:30", "2pm", "14:00", "4:30 PM", "11am"]
PRODUCTS = ["headphones", "running shoes", "coffee maker", "laptop stand", "desk lamp", "backpack"]
TOPICS = ["AI", "climate tech", "design systems", "remote work", "personal finance", "startups"]

SIGNATURES = [
    "",
    "",
    "\n\nBest,\n{first}",
    "\n\nThanks,\n{first} {last}",
    "\n\nKind regards,\n{first} {last}\n{company}",
    "\n\nSent from my phone",
]
FOOTER_UNSUB = "\n\nYou are receiving this email because you signed up at {domain}. Unsubscribe | Manage preferences"
FOOTER_LEGAL = (
    "\n\n{company} Inc. · 100 Example Street · This is an automated message, please do not reply."
)


@dataclass
class Family:
    name: str
    labels: tuple[L, ...]
    subjects: list[str]
    bodies: list[str]
    sender: str  # "person" | "company" | "noreply"
    unsubscribe_rate: float = 0.0
    bulk_rate: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)


FAMILIES: list[Family] = [
    Family(
        "business_update",
        (L.BUSINESS,),
        [
            "Q{n} roadmap review",
            "Re: contract draft for {company}",
            "Notes from today's sync",
            "Budget numbers for next quarter",
            "Proposal feedback",
            "Re: vendor onboarding",
        ],
        [
            "Hi {first},\n\nI went through the contract draft for {company}. Section 4 needs legal review before we sign. Can you share the redlines?",
            "Hi team,\n\nAttached are the notes from today's sync. Main decisions: we ship the pilot with {company} and revisit pricing after the first month.",
            "{first},\n\nThe client asked for an updated proposal with the revised scope. I've added the new milestones; let me know what you think.",
            "Hello,\n\nFollowing up on the vendor onboarding. Procurement approved the purchase order, so we can move forward with the integration work.",
            "Hi {first}, quick heads-up: the board deck needs the revenue chart updated with last month's figures before the review.",
        ],
        "person",
    ),
    Family(
        "meeting_invite",
        (L.BUSINESS, L.EVENTS),
        [
            "Invitation: project kickoff {day} {time}",
            "Meeting: design review",
            "Workshop with {company} on {day}",
        ],
        [
            "Hi {first},\n\nYou're invited to the project kickoff with {company} on {day} at {time}. Agenda: scope, timeline and owners. Join link inside the calendar invite.",
            "Hello,\n\nPlease join the design review on {day} at {time} in room 3B or online. We'll walk through the new onboarding flow.",
            "Hi all, we're hosting a half-day workshop with {company} on {day}. Please confirm attendance so we can book the room.",
            "{first}, can we meet {day} at {time} to go over the quarterly plan with the leadership team?",
        ],
        "person",
    ),
    Family(
        "support_ticket",
        (L.CUSTOMER_SUPPORT,),
        [
            "Re: Ticket #{num} - {product} not working",
            "Your support request has been updated",
            "We've received your request (#{num})",
            "Case {num}: next steps",
        ],
        [
            "Hello {first},\n\nThanks for contacting {company} Support. Our agent replied to your ticket #{num}. Please try resetting the device and let us know if the issue persists.",
            "Hi,\n\nYour case {num} has been escalated to our technical team. We'll get back to you within 48 hours.",
            "Dear customer,\n\nWe received your request about the {product}. A support specialist will contact you shortly. Reference: {num}.",
            "Hi {first}, we're following up on your support ticket. Did the troubleshooting steps resolve the problem? Reply to this email to reopen the case.",
            "Hello, this is {first} from the {company} help desk. I've checked your account settings and fixed the sync error you reported.",
        ],
        "company",
        unsubscribe_rate=0.1,
    ),
    Family(
        "refund",
        (L.CUSTOMER_SUPPORT, L.FINANCE),
        [
            "Your refund for order #{num}",
            "Refund processed",
            "Re: missing refund (case {num})",
        ],
        [
            "Hi {first},\n\nWe've processed a refund of {amount} for order #{num}. It may take 5-10 business days to appear on your statement.",
            "Hello,\n\nOur team reviewed your case {num} and approved a refund of {amount} to your original payment method.",
            "Dear {first}, sorry for the trouble with your {product}. A refund of {amount} has been issued and a return label is attached.",
        ],
        "company",
    ),
    Family(
        "event_invite",
        (L.EVENTS,),
        [
            "You're invited: {topic} meetup in {city}",
            "Register now: {topic} summit",
            "Your ticket for DevConf {city}",
            "Join our webinar on {topic}",
        ],
        [
            "Hi {first},\n\nJoin us for the {topic} meetup in {city} on {day} at {time}. Talks, demos and networking. RSVP to save your spot.",
            "Hello,\n\nYou're registered for the {topic} summit on {day}. Doors open at {time}. Bring this ticket to the registration desk.",
            "Hi {first}, our free webinar on {topic} starts {day} at {time}. Click the link to add it to your calendar.",
            "Dear attendee,\n\nThe conference agenda for {city} is now live. Keynotes start at {time} on {day}; workshops require separate registration.",
            "Hey {first}! We're throwing a small launch party at our {city} office {day}. Drinks and demos from {time}. Hope to see you!",
        ],
        "company",
        unsubscribe_rate=0.3,
    ),
    Family(
        "invoice",
        (L.FINANCE,),
        [
            "Invoice #{num} from {company}",
            "Your {company} receipt",
            "Payment received - thank you",
            "Your monthly statement is ready",
        ],
        [
            "Hi {first},\n\nYour invoice #{num} for {amount} is attached. Payment is due by {day}. Thank you for your business.",
            "Hello,\n\nWe received your payment of {amount}. Your receipt is attached for your records.",
            "Dear customer,\n\nYour monthly bank statement is now available in online banking. Balance: {amount}.",
            "Hi {first}, here is your receipt for {amount}. Order total includes tax. Keep this email for your records.",
            "Hello,\n\nYour salary payment of {amount} has been deposited. The payslip is available in the employee portal.",
        ],
        "noreply",
        unsubscribe_rate=0.15,
    ),
    Family(
        "payment_due",
        (L.FINANCE, L.REMINDERS),
        [
            "Reminder: invoice #{num} due {day}",
            "Your payment is due soon",
            "Action needed: card payment due",
        ],
        [
            "Hi {first},\n\nThis is a reminder that invoice #{num} for {amount} is due on {day}. Please pay to avoid a late fee.",
            "Hello,\n\nYour credit card payment of {amount} is due {day}. Set up autopay to never miss a payment.",
            "Dear {first}, a friendly reminder that your rent of {amount} is due {day}.",
        ],
        "noreply",
    ),
    Family(
        "job_application_confirmation",
        (L.JOB_APPLICATION,),
        [
            "Thanks for applying to {company}",
            "Your application for {role}",
            "Application received: {role}",
        ],
        [
            "Hi {first},\n\nThank you for applying for the {role} position at {company}. Our recruiting team will review your application and get back to you.",
            "Dear {first},\n\nWe have received your application for {role}. If your profile matches, a recruiter will reach out within two weeks.",
            "Hello {first}, your application to {company} was submitted successfully. You can track its status in the candidate portal.",
            "Hi {first}, unfortunately we've decided to move forward with other candidates for the {role} role. We'll keep your CV on file.",
            "Congratulations {first}! We're pleased to offer you the {role} position at {company}. The offer letter is attached.",
        ],
        "noreply",
    ),
    Family(
        "interview_invite",
        (L.JOB_APPLICATION, L.EVENTS),
        [
            "Interview invitation: {role} at {company}",
            "Next steps: technical interview",
            "Schedule your interview with {company}",
        ],
        [
            "Hi {first},\n\nWe'd like to invite you to a 45-minute interview for the {role} position on {day} at {time}. Please confirm your availability.",
            "Hello {first},\n\nCongratulations on moving to the next stage! Please book a slot for your technical interview with our engineering team using the scheduling link.",
            "Dear {first}, the hiring manager at {company} would like to meet you {day} at {time} for a final-round interview.",
            "Hi {first}, thanks for completing the assessment. We'd love to schedule an onsite interview in {city} next week.",
        ],
        "person",
    ),
    Family(
        "recruiter_outreach",
        (L.JOB_APPLICATION,),
        [
            "Opportunity: {role} at {company}",
            "Quick question about your next role",
            "{role} role - interested?",
        ],
        [
            "Hi {first},\n\nI'm a recruiter at {company}. Your background looks like a great fit for our {role} opening. Open to a quick call?",
            "Hello {first}, I came across your profile and wanted to reach out about a {role} position. The team is growing fast.",
            "Hi {first}, are you open to new opportunities? We're hiring a {role} in {city}, hybrid, competitive salary.",
        ],
        "person",
    ),
    Family(
        "newsletter",
        (L.NEWSLETTERS,),
        [
            "The Weekly Byte: {topic} edition",
            "This week in {topic}",
            "{company} Digest #{num}",
            "5 stories about {topic} you missed",
        ],
        [
            "In this issue: what's new in {topic}, an interview with a founder, and the best long reads of the week.\n\nRead online.",
            "Good morning! Here are this week's top stories on {topic}, curated by our editors. Plus: our pick of upcoming events.",
            "Welcome to issue #{num}. Today: a deep dive into {topic}, three tools we love, and reader questions.",
            "Our editors picked the stories you shouldn't miss this week, from {topic} to the latest research.",
            "The {company} monthly roundup: product updates, community highlights and a {topic} explainer.",
        ],
        "noreply",
        unsubscribe_rate=0.95,
        bulk_rate=0.5,
    ),
    Family(
        "travel_newsletter",
        (L.NEWSLETTERS, L.TRAVEL),
        [
            "Wanderlust weekly: {city} guide",
            "Our favourite trips this month",
        ],
        [
            "This week: a 48-hour guide to {city}, budget travel tips and the best time to book flights.",
            "Travel stories from our readers, a packing checklist and five hidden gems in {city}.",
            "Destination of the month: {city}. Where to eat, where to stay and how to get around.",
        ],
        "noreply",
        unsubscribe_rate=0.95,
        bulk_rate=0.5,
    ),
    Family(
        "personal",
        (L.PERSONAL,),
        [
            "Sunday lunch?",
            "Photos from the weekend",
            "Happy birthday!",
            "Re: catching up",
            "Long time no see",
        ],
        [
            "Hi {first}!\n\nAre you coming on Sunday? Mum is making lasagne. Let me know by Friday!",
            "Hey, here are the photos from the weekend at the lake. Miss you already, we should do it again soon.",
            "Happy birthday {first}! Hope you have an amazing day. Dinner is on me next time you're in {city}.",
            "Hi! How have you been? It's been ages. Call me when you have a minute, I have news.",
            "{first}, can you water the plants while I'm away? The key is under the blue pot. Thanks so much!",
        ],
        "person",
    ),
    Family(
        "personal_plans",
        (L.PERSONAL, L.EVENTS),
        [
            "Party at ours on {day}!",
            "Dinner {day}?",
        ],
        [
            "Hey {first}, we're having a small party at our place on {day} from {time}. Bring someone if you like!",
            "Hi! Want to grab dinner {day} at {time}? There's a new place near the station I've been wanting to try.",
            "We're getting tickets for the concert in {city} on {day}, want to come with us?",
        ],
        "person",
    ),
    Family(
        "promotion",
        (L.PROMOTIONS,),
        [
            "48h only: {pct}% off everything",
            "Your exclusive offer inside",
            "New arrivals you'll love",
            "Last chance: free shipping ends tonight",
            "{first}, we picked these {product} for you",
        ],
        [
            "Black week starts now! Get {pct}% off all {product} with code SAVE{pct}. Shop now before it's gone.",
            "Hi {first}, as a valued member you get early access to our new collection. Free shipping on orders over {amount}.",
            "Don't miss out: our biggest sale of the year ends tonight. Up to {pct}% off {product} and more.",
            "Treat yourself! Discover the new {product} range and enjoy a welcome discount on your first order.",
            "Limited stock alert: the {product} you viewed is almost sold out. Order now and save {pct}%.",
        ],
        "noreply",
        unsubscribe_rate=0.95,
        bulk_rate=0.3,
    ),
    Family(
        "promo_jobs_trap",
        (L.PROMOTIONS,),
        [
            "Upgrade to Premium and get hired faster",
            "{pct}% off our career coaching bundle",
        ],
        [
            "Land your dream job! Upgrade to JobBoost Premium today and get {pct}% off. Stand out to recruiters with featured profiles.",
            "Our career coaching bundle is {pct}% off this week only: CV review, interview prep and salary negotiation guides.",
            "Special offer: unlock unlimited job alerts and resume templates for just {amount} per month.",
        ],
        "noreply",
        unsubscribe_rate=0.9,
    ),
    Family(
        "promo_event_trap",
        (L.PROMOTIONS,),
        [
            "Early-bird tickets {pct}% off",
            "Festival passes on sale now",
        ],
        [
            "Early-bird sale! Save {pct}% on festival passes until {day}. Limited quantities, buy now.",
            "Concert season is here: get {pct}% off tickets with code MUSIC{pct}. Offer ends soon.",
            "Flash sale on theatre tickets this weekend only. Book now and save up to {pct}%.",
        ],
        "noreply",
        unsubscribe_rate=0.9,
    ),
    Family(
        "reminder",
        (L.REMINDERS,),
        [
            "Reminder: appointment {day} at {time}",
            "Don't forget: renewal due {day}",
            "Your subscription renews soon",
        ],
        [
            "Hi {first},\n\nThis is a reminder of your dentist appointment on {day} at {time}. Reply C to confirm or R to reschedule.",
            "Hello,\n\nYour passport expires soon. Remember to book a renewal appointment before {day}.",
            "Hi {first}, your gym membership renews on {day}. No action is needed if you want to continue.",
            "Reminder: your library books are due {day}. Renew online to avoid late fees.",
        ],
        "noreply",
        unsubscribe_rate=0.1,
    ),
    Family(
        "event_reminder",
        (L.EVENTS, L.REMINDERS),
        [
            "Reminder: {topic} webinar starts in 1 hour",
            "Tomorrow: your workshop in {city}",
        ],
        [
            "Hi {first}, a quick reminder that the {topic} webinar starts {day} at {time}. Here's your join link.",
            "Just a reminder: your workshop in {city} is {day} at {time}. Please arrive 10 minutes early.",
            "Don't forget your ticket for the {topic} meetup {day}. Doors open at {time}.",
        ],
        "noreply",
        unsubscribe_rate=0.2,
    ),
    Family(
        "security",
        (L.SECURITY_ACCOUNT,),
        [
            "New sign-in to your account",
            "Your verification code",
            "Password reset request",
            "Security alert: new device",
            "Confirm your email address",
        ],
        [
            "We noticed a new sign-in to your {company} account from Chrome on Linux in {city}. If this was you, no action is needed. If not, secure your account now.",
            "Your verification code is {num}. It expires in 10 minutes. Never share this code with anyone.",
            "Someone requested a password reset for your account. If it was you, use the link below. If not, you can ignore this email.",
            "Please confirm your email address to finish setting up your {company} account.",
            "Two-step verification was turned on for your account. If you didn't make this change, contact support immediately.",
        ],
        "noreply",
    ),
    Family(
        "flight_booking",
        (L.TRAVEL,),
        [
            "Your flight to {city}: check-in open",
            "Booking confirmation {code}",
            "Itinerary update for your trip",
        ],
        [
            "Hi {first},\n\nCheck-in is now open for flight CA {num} to {city} on {day}, departing {time}. Your boarding pass is attached.",
            "Your hotel booking in {city} is confirmed. Check-in from {time} on {day}. Booking reference {code}.",
            "Important: your flight to {city} has a new departure time of {time}. Please review your itinerary.",
            "Hi {first}, your train to {city} departs {day} at {time} from platform 4. Seat 12A, coach 7.",
        ],
        "noreply",
    ),
    Family(
        "travel_receipt",
        (L.TRAVEL, L.FINANCE),
        [
            "Receipt for your trip to {city}",
            "Your booking payment of {amount}",
        ],
        [
            "Thanks for booking with us! Your payment of {amount} for the flight to {city} has been received. Receipt attached.",
            "Payment confirmation: {amount} charged for your hotel in {city}, {day}. VAT invoice attached.",
            "Your car rental in {city} is paid: {amount}. Pick-up {day} at {time}.",
        ],
        "noreply",
        unsubscribe_rate=0.2,
    ),
]


def _fill(template: str, rng: random.Random, ctx: dict[str, str]) -> str:
    return template.format(**ctx)


def _context(rng: random.Random) -> dict[str, str]:
    company = rng.choice(COMPANIES)
    return {
        "first": rng.choice(FIRST),
        "last": rng.choice(LAST),
        "company": company,
        "role": rng.choice(ROLES),
        "city": rng.choice(CITIES),
        "day": rng.choice(DAYS),
        "time": rng.choice(TIMES),
        "product": rng.choice(PRODUCTS),
        "topic": rng.choice(TOPICS),
        "num": str(rng.randint(100, 99999)),
        "n": str(rng.randint(1, 4)),
        "pct": str(rng.choice([10, 15, 20, 25, 30, 40, 50])),
        "amount": rng.choice(["$42.00", "€120", "$1,250.00", "£9.99", "€37.50", "$300"]),
        "code": "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6)),
        "domain": company.lower().replace(" ", "").replace("'", "") + ".example.com",
    }


def _sender(kind: str, ctx: dict[str, str], rng: random.Random) -> tuple[str, str]:
    domain = ctx["domain"]
    if kind == "person":
        return (
            f"{ctx['first'].lower()}.{ctx['last'].lower()}@{domain}",
            f"{ctx['first']} {ctx['last']}",
        )
    if kind == "noreply":
        local = rng.choice(["no-reply", "noreply", "notifications", "info", "news"])
        return f"{local}@{domain}", ctx["company"]
    return f"support@{domain}", f"{ctx['company']} Support"


def split_of(template_index: int, n_templates: int) -> str:
    """Last body template of each family → test, second-to-last → validation, rest → train."""
    if template_index == n_templates - 1:
        return "test"
    if template_index == n_templates - 2 and n_templates >= 3:
        return "validation"
    return "train"


def generate(per_family: int = 160, seed: int = 20261126) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    rows: list[dict[str, Any]] = []
    for family in FAMILIES:
        for i in range(per_family):
            body_index = i % len(family.bodies)
            ctx = _context(rng)
            address, name = _sender(family.sender, ctx, rng)
            body = _fill(family.bodies[body_index], rng, ctx)
            body += _fill(rng.choice(SIGNATURES), rng, ctx) if family.sender == "person" else ""
            unsubscribe = rng.random() < family.unsubscribe_rate
            if unsubscribe:
                body += FOOTER_UNSUB.format(**ctx)
            elif family.sender == "noreply" and rng.random() < 0.5:
                body += FOOTER_LEGAL.format(**ctx)
            rows.append(
                {
                    "id": f"{family.name}-{i}",
                    "family": family.name,
                    "template": body_index,
                    "split": split_of(body_index, len(family.bodies)),
                    "subject": _fill(rng.choice(family.subjects), rng, ctx),
                    "body": body,
                    "sender_address": address,
                    "sender_name": name,
                    "list_unsubscribe": unsubscribe,
                    "precedence": "bulk" if rng.random() < family.bulk_rate else None,
                    "labels": sorted(label.value for label in family.labels),
                }
            )
    rng.shuffle(rows)
    return rows
