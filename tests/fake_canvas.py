"""Fictional Canvas API payloads. No real courses, people, or schools."""

BASE = "https://canvas.example.edu"
CID = 424242

PROFILE = {
    "id": 10001,
    "name": "Alex Example",
    "primary_email": "alex@example.com",
    "calendar": {"ics": f"{BASE}/feeds/calendars/user_example.ics"},
}

COURSE = {
    "id": CID,
    "course_code": "DEMO 210",
    "name": "Example Systems",
    "term": {"name": "Example Term"},
    "teachers": [{"display_name": "Dr. Avery Quinn"}],
    "syllabus_body": (
        "<h1>Syllabus</h1><p>Read the "
        "<a href=\"https://example.com/week-1\">week 1</a> notes. "
        "<script>alert(1)</script></p>"
    ),
    "enrollments": [{
        "computed_current_score": 95,
        "computed_current_grade": "A",
    }],
}

ASSIGNMENT = {
    "id": 555,
    "name": "Lab 1 Hello Widget",
    "due_at": "2026-06-03T15:00:00Z",
    "updated_at": "2026-05-01T12:00:00Z",
    "points_possible": 10,
    "submission_types": ["online_text_entry"],
    "submission": {"workflow_state": "unsubmitted", "score": None},
    "html_url": f"{BASE}/courses/{CID}/assignments/555",
    "description": "<p>Write a short example.</p>",
}

ANN = {
    "id": 77,
    "title": "Welcome",
    "posted_at": "2026-05-02T12:00:00Z",
    "message": "<p>Class starts on time.</p>",
    "html_url": f"{BASE}/courses/{CID}/discussion_topics/77",
    "author": {"display_name": "Dr. Avery Quinn"},
    "is_announcement": True,
}

DISC = {
    "id": 88,
    "title": "Introduce yourself",
    "posted_at": "2026-05-03T12:00:00Z",
    "last_reply_at": "2026-05-04T12:00:00Z",
    "message": "<p>Say hello.</p>",
    "html_url": f"{BASE}/courses/{CID}/discussion_topics/88",
    "is_announcement": False,
    "discussion_subentry_count": 2,
}

PAGE = {
    "page_id": 9,
    "url": "week-1",
    "title": "Week 1",
    "updated_at": "2026-05-05T12:00:00Z",
    "html_url": f"{BASE}/courses/{CID}/pages/week-1",
}

PAGE_FULL = {"body": "<p>Read chapter 1.</p>", "title": "Week 1", "url": "week-1"}

MODULE = {
    "name": "Week 1",
    "items": [{
        "indent": 0,
        "type": "Page",
        "title": "Week 1",
        "html_url": f"{BASE}/courses/{CID}/pages/week-1",
        "content_details": {},
    }],
}

QUIZ = {
    "id": 33,
    "title": "Quiz 1",
    "due_at": "2026-06-04T15:00:00Z",
    "updated_at": "2026-05-06T12:00:00Z",
    "html_url": f"{BASE}/courses/{CID}/quizzes/33",
}

EVENT = {
    "id": 44,
    "title": "Review session",
    "start_at": "2026-06-05T18:00:00Z",
    "updated_at": "2026-05-07T12:00:00Z",
    "html_url": f"{BASE}/courses/{CID}/calendar",
    "location_name": "Room 101",
}

CONV = {
    "id": 12,
    "subject": "Office hours",
    "last_message_at": "2026-05-08T12:00:00Z",
    "message_count": 1,
    "workflow_state": "unread",
    "participants": [{"id": 2, "name": "Jordan Example"}],
}

CONV_FULL = {
    "id": 12,
    "participants": [{"id": 2, "name": "Jordan Example"}],
    "messages": [{
        "author_id": 2,
        "created_at": "2026-05-08T12:00:00Z",
        "body": "See you in the lab.",
    }],
}

TODO = [{
    "context_name": "Example Systems",
    "assignment": {
        "name": "Lab 1 Hello Widget",
        "due_at": ASSIGNMENT["due_at"],
        "html_url": ASSIGNMENT["html_url"],
    },
}]

UPCOMING = [{
    "start_at": EVENT["start_at"],
    "title": "Review session",
    "context_name": "Example Systems",
}]


def fake_api_get(cfg, path, params=None, paginate=True, max_pages=20):
    params = params or {}
    if path == "users/self/profile":
        return PROFILE
    if path == "courses":
        return [dict(COURSE)]
    if path == "users/self/todo":
        return TODO
    if path == "users/self/upcoming_events":
        return UPCOMING
    if path == f"courses/{CID}/assignments":
        return [dict(ASSIGNMENT)]
    if path == f"courses/{CID}/discussion_topics":
        if str(params.get("only_announcements", "")).lower() == "true":
            return [dict(ANN)]
        return [dict(ANN), dict(DISC)]
    if path == f"courses/{CID}/pages":
        return [dict(PAGE)]
    if path == f"courses/{CID}/pages/week-1":
        return dict(PAGE_FULL)
    if path == f"courses/{CID}/modules":
        return [MODULE]
    if path == f"courses/{CID}/quizzes":
        return [dict(QUIZ)]
    if path == "calendar_events":
        return [dict(EVENT)]
    if path == "conversations":
        return [dict(CONV)]
    if path == "conversations/12":
        return dict(CONV_FULL)
    if path == "announcements":
        return [dict(ANN)]
    raise AssertionError(f"unexpected GET {path} {params}")
