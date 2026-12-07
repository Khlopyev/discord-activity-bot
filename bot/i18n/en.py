"""English catalog. Text rules are in docs/LANGUAGE.md."""

MESSAGES = {
    # Time
    "time.error.format": "Enter a date and time like 2027-01-30 19:00. You can add an offset, such as +03:00.",
    "time.error.year": "The year must be between 2000 and 2099.",
    "time.error.ambiguous": "Clocks change at this time, so it is skipped or repeated. Add an offset, such as +03:00.",

    # Sign-up errors
    "signup.error.input": "Title: up to 100 characters. Places: 1 to 100.",
    "signup.error.too_long": "This text is too long: {limit} characters max.",
    "signup.error.duration": "Duration: 1 to 1440 minutes.",
    "signup.error.create_failed": "Couldn't create the event in this channel.",
    "signup.error.not_found": "There's no event with this number in this channel.",
    "signup.error.closed": "Sign-ups for this event are closed.",
    "signup.error.join_first": "Sign up for the event first.",
    "signup.error.reserve_checkin": "You're on the waitlist. You can check in once you move to the main roster.",
    "signup.error.event_closed": "The event is closed.",
    "signup.error.players": "Players available: {count}. Each team needs at least one player.",
    "signup.error.image": "The image must be PNG, JPG, GIF or WEBP.",
    "signup.error.permission": "You need the Manage Server permission for this.",

    # Private reply to a button
    "signup.position.none": "You're not signed up.",
    "signup.position.maybe": "You answered “maybe”. No spot is held for you.",
    "signup.position.no": "You said you're not going.",
    "signup.position.main": "You're in the main roster, spot {place} of {capacity}.",
    "signup.position.checked_in": "You're checked in.",
    "signup.position.can_check_in": "You can check in now.",
    "signup.position.reserve": "You're on the waitlist, number {number}.",
    "signup.reply.closed": "Sign-ups are closed.",
    "signup.reply.counts": "Roster: {main}/{capacity} · waitlist: {reserve}",

    # Buttons
    "signup.button.join": "Going",
    "signup.button.maybe": "Maybe",
    "signup.button.no": "Not going",
    "signup.button.checkin": "I'm here",
    "signup.button.status": "My spot",
    "signup.button.leave": "Leave",

    # Card
    "signup.card.time": "Time",
    "signup.card.location": "Location",
    "signup.card.closed_name": "Sign-ups closed",
    "signup.card.closed_value": "The roster has been deleted.",
    "signup.card.roster": "Roster",
    "signup.card.hidden_summary": ("✅ Going: {main}/{capacity} · ⏳ waitlist: {reserve}\n"
                                   "❓ Maybe: {maybe} · ❌ not going: {no}\n"
                                   "Only the organizer sees the list. Check your spot with “My spot”."),
    "signup.card.going": "✅ Going ({count}/{capacity})",
    "signup.card.reserve": "⏳ Waitlist ({count})",
    "signup.card.maybe": "❓ Maybe ({count})",
    "signup.card.no": "❌ Not going ({count})",
    "signup.card.more": "…and {n} more",
    "signup.card.footer": "Event #{event} · once the roster is full, new sign-ups join the waitlist",
    "signup.card.footer_ready": "Event #{event} · once the roster is full, new sign-ups join the waitlist · ✔ checked in",
    "signup.card.footer_closed": "Event #{event}",

    # Organizer commands
    "signup.publish.done": "Event card posted: {url}",
    "signup.publish.failed": ("Event #{event} is saved, but the card couldn't be posted. Make sure the bot can "
                              "send messages and embed links in this channel, then run /signup publish."),
    "signup.publish.thread_failed": "Couldn't create a thread: the bot needs the Create Public Threads permission.",
    "signup.publish.closed": "Sign-ups are already closed.",
    "signup.edit.done": "Event #{event} updated.",
    "signup.edit.empty": "Specify at least one field to change.",
    "signup.list.title": "Open events",
    "signup.list.row": "#{event} · {title} · places: {capacity}",
    "signup.list.empty": "There are no open events in this channel.",
    "signup.roster.main": "{place}. <@{user}> · {status}",
    "signup.roster.here": "checked in",
    "signup.roster.waiting": "not checked in",
    "signup.roster.reserve": "Waitlist {number}. <@{user}>",
    "signup.roster.maybe": "Maybe: {users}",
    "signup.roster.no": "Not going: {users}",
    "signup.roster.closed": "Sign-ups are closed and the roster has been deleted.",
    "signup.roster.empty": "No one has signed up yet.",
    "signup.teams.team": "**Team {number}** · {players}",
    "signup.teams.ready_only": "Checked-in players only",
    "signup.teams.everyone": "Whole main roster",
    "signup.close.confirm": "Confirm to close: the buttons will disappear and the roster will be deleted.",
    "signup.close.done": "Sign-ups closed, the roster has been deleted.",
}
