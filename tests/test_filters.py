import pytest


@pytest.mark.parametrize("loc", [
    "Toronto, ON", "Toronto, Ontario", "Remote (Canada)", "Canada - Remote", "Canada",
    "CAN - Alberta - Calgary", "Montréal, Quebec", "Victoria, BC", "London, ON",
    "Seattle, WA; Toronto, ON", "San Francisco, Palo Alto, Los Angeles, Toronto",
    "Richmond Hill, ON", "Home-Canada",
    "Halifax", "Victoria", "Guelph", "Kelowna", "Brampton", "St. John's", "North York", "Thunder Bay", "Moncton",
    "St. John's, NL, ca", "Charlottetown, PE", "Iqaluit, NU", "Yellowknife, NT", "Dawson City, Yukon", "Labrador City, NL",
])
def test_canadian_locations_kept(filters, loc):
    assert filters.canadian_location(loc) is not None


@pytest.mark.parametrize("loc", [
    "Vancouver, Washington", "Vancouver, WA", "Ottawa, Illinois", "Waterloo, Wisconsin",
    "United States", "USA", "Remote - US", "Victoria, Australia", "London, UK",
    "Halifax, UK", "Seattle, WA", "Not specified", "",
    "Halifax, England", "Melbourne, Victoria, Australia", "Victoria Street, London, UK", "North Yorkshire",
    "London", "Richmond", "Surrey",
])
def test_non_canadian_locations_dropped(filters, loc):
    assert filters.canadian_location(loc) is None


def test_multi_location_returns_first_canadian_part(filters):
    assert filters.canadian_location("Seattle, WA; Toronto, ON; Calgary, AB") == "Toronto, ON"


@pytest.mark.parametrize("title", [
    "Software Engineer", "Backend Developer", "Data Analyst", "Machine Learning Engineer",
    "AI Engineer", "DevOps Engineer", "Cloud Platform Engineer", "Frontend Developer",
    "Software Engineering Graduate", "Security Analyst", "BI Developer", "SRE",
    "Automation Specialist", "Cyber Security Analyst", "Database Administrator",
    "Full-Stack Engineer", "Analytics Engineer",
])
def test_strong_titles(filters, title):
    assert filters.title_tier(title) == "strong"


@pytest.mark.parametrize("title", [
    "Engineer", "Applications Engineer", "Business Analyst", "Technical Specialist",
    "Test Specialist", "QA Tester", "Integration Engineer", "Research Scientist",
    "Technical Consultant",
])
def test_weak_titles(filters, title):
    assert filters.title_tier(title) == "weak"


@pytest.mark.parametrize("title", ["Barista", "Retail Associate", "Accountant", "Paint Worker"])
def test_non_tech_titles_do_not_match(filters, title):
    assert filters.title_tier(title) is None


@pytest.mark.parametrize("title", [
    "Facilities Engineer", "Engineering Project Coordinator", "Marketing Specialist, Events", "#51167 Data Annotator", "Security Coordinator (Airport)", "Programmer, Aquatics", "Geomatics Data Technician", "Journalist, Data",
    "Production Supervisor", "Superviseur de production", "Production Team Leader",
    "Administrative Assistant, Data Entry", "Technical Recruiter",
    "ASSISTANT VICE-PRESIDENT, DATA & AI", "Vice President, Engineering", "Vice-President Data Science",
    "AVP, Analytics", "Assistant Vice President - Technology", "Assistant Vice-President",
])
def test_hard_excludes(filters, title):
    assert not filters.title_not_excluded(title)


@pytest.mark.parametrize("title", [
    "Senior Software Engineer", "Sr. Data Analyst", "Staff Engineer", "Principal Developer",
    "Tech Lead", "Engineering Manager", "Director of Engineering", "Head of Data",
    "Solutions Architect", "Software Engineer II", "Data Engineer III", "Developer IV",
    "Intermediate Developer", "VP Engineering", "Mechanical Engineer", "Electrical Engineer",
    "Field Service Engineer", "Sales Engineer", "Security Guard",
])
def test_senior_and_non_software_titles_excluded(filters, title):
    assert not filters.title_not_excluded(title)


@pytest.mark.parametrize("title", [
    "Security Concierge (Part Time Overnights) - Hamilton", "Security Parking Attendant - London",
    "Parking Enforcement Officer", "Security Guard", "Night Guard", "Armed Guard - Security",
    "Security Officer", "Information Security Officer", "Custodian", "Building Custodian, Data Centre",
    "AI Fluency & Innovation Teacher (Grades 11/12)", "Computer Science Teacher", "Lot Attendant",
    "Service Attendant - Software Retail",
])
def test_non_tech_service_roles_are_excluded(filters, title):
    assert not filters.title_not_excluded(title)


@pytest.mark.parametrize("title", [
    "AI Guardrails Engineer", "Guardian Platform Developer", "Security Engineer", "Cyber Security Analyst",
    "Security Operations Analyst", "Software Engineer, Payments Platform Integrations",
    "Teaching Platform Developer", "Application Security Engineer",
])
def test_the_new_excludes_do_not_hit_real_tech_titles(filters, title):
    assert filters.title_not_excluded(title)


def test_vice_president_excludes_do_not_hit_lookalikes(filters):
    for title in ("Service Engineer", "Advice Analyst Developer", "Software Developer"):
        assert filters.title_not_excluded(title)


@pytest.mark.parametrize("title", [
    "Software Engineer", "Junior Developer", "Software Engineer New Grad", "Leadership Program Analyst",
    "Software Engineer in Test", "Data Engineer I", "Internal Tools Engineer",
])
def test_entry_level_and_lookalike_titles_not_excluded(filters, title):
    assert filters.title_not_excluded(title)
    assert filters.not_student_only(title)


@pytest.mark.parametrize("title", [
    "Software Engineer Intern", "Software Development Internship (Summer 2027)", "Co-op Developer",
    "Student Developer", "PEY Software", "Data Analyst - Winter 2027", "Developer (Fall 2026)",
])
def test_student_only_titles_dropped(filters, title):
    assert not filters.not_student_only(title)


def test_company_blocklist(filters):
    assert not filters.company_ok("Jobgether")
    assert not filters.company_ok("USA Survey Job")  # normalised substring match
    assert filters.company_ok("Shopify")


def test_french_only_titles_dropped_but_bilingual_kept(filters):
    assert not filters.language_ok("Ingénieur logiciel")
    assert not filters.language_ok("Analyste de données")
    assert filters.language_ok("Data Analyst / Analyste de données")      # English first: kept
    assert filters.language_ok("Software Engineer")


def test_bi_means_business_intelligence_only_in_capitals(filters):
    assert filters.title_tier("BI Developer") == "strong"
    assert filters.title_tier("Server- 38 Hours Bi Weekly; 7am-3pm Shifts") is None


@pytest.mark.parametrize("loc, title, tags", [
    ("Vancouver, BC", "", ["BC"]), ("Burnaby", "", ["BC"]), ("Victoria, British Columbia, Canada", "", ["BC"]),
    ("Remote, Canada", "", ["Remote"]), ("Canada - Remote", "", ["Remote"]), ("Remote (Canada)", "", ["Remote"]),
    ("Remote - British Columbia", "", ["BC", "Remote"]),              # two tags on one job
    ("Remote, Ontario, Canada", "", ["Remote", "Ontario"]),
    ("Calgary, AB", "", ["Alberta"]), ("Toronto, ON", "", ["Ontario"]), ("Waterloo", "", ["Ontario"]),
    ("Calgary, AB", "Developer (Remote)", ["Remote", "Alberta"]),     # the title can say it too
    ("Toronto, ON; Vancouver, BC", "", ["BC", "Ontario"]),            # every wanted province, in the owner's order
    ("Regina, SK; Calgary, AB", "", ["Alberta"]),
    ("Regina, SK", "", ["Other"]), ("Winnipeg, MB, Canada", "", ["Other"]), ("Halifax, NS", "", ["Other"]),
    ("Canada", "", ["Canada"]), ("Langbank, Canada", "", ["Canada"]),
    ("Toronto, ON; Canada", "", ["Ontario"]),                         # "Canada" only when nothing is more precise
    ("Seattle, WA", "", []),
])
def test_province_tags(filters, loc, title, tags):
    assert filters.provinces(loc, title) == tags


def test_the_place_shown_is_the_first_in_the_owners_order(filters):
    assert filters.best_part("Regina, SK; Toronto, ON; Vancouver, BC") == "Vancouver, BC"
    assert filters.best_part("Seattle, WA") is None


@pytest.mark.parametrize("title, tier", [
    ("Software Developer", "core"), ("Data Scientist", "core"), ("Marketing Data Analyst", "core"),
    ("QA Analyst", "adjacent"), ("Junior Systems Analyst", "adjacent"), ("QA Engineer", "adjacent"),
    ("IT Support Analyst", "support"), ("Help Desk Technician", "support"), ("Network Administrator", "support"),
    ("Service Desk Analyst I", "support"), ("SOC Analyst", "support"), ("IAM Analyst", "support"),
    ("IT Security Analyst", "core"), ("Junior Systems Administrator", "support"),
    ("Treasury Analyst", "generic"), ("Solutions Engineer", "generic"), ("2027 Graduate Program, Enterprise Solutions", "generic"),
    ("Registered Nurse", None),
])
def test_role_tier(filters, title, tier):
    assert filters.role_tier(title) == tier


def test_a_german_posting_relabelled_as_canadian_is_not_kept(filters):
    assert not filters.title_location_ok("9499 | Full Stack Developer (m/w/d)")
    assert filters.title_location_ok("Full Stack Developer")


def test_a_french_title_with_an_english_gloss_is_french(filters):
    assert not filters.language_ok("Concepteur de solutions de sécurité (Security Solutions Design)")
    assert filters.language_ok("Software Developer")


@pytest.mark.parametrize("title", [
    "Desktop Support Technician", "IT Service Desk Analyst", "Help Desk Analyst Tier 1", "IT Support Specialist",
    "Junior Systems Administrator", "SOC Analyst I", "IAM Analyst", "Identity and Access Management Analyst",
    "IT Assistant", "Technical Support Engineer", "Application Support Analyst", "IT Analyst",
])
def test_it_service_desk_titles_pass(filters, title):
    assert filters.title_tier(title) == "strong" and filters.title_not_excluded(title)


@pytest.mark.parametrize("title", [
    "Senior Service Desk Analyst", "IT Manager", "IT Support Lead", "IT Procurement Specialist", "IT Recruiter",
    "Data Centre Technician", "Security Systems Technician", "Sales Assistant",
])
def test_it_service_desk_track_keeps_its_excludes(filters, title):
    assert not filters.title_not_excluded(title)


def test_lower_case_it_is_not_an_it_title(filters):
    assert filters.role_tier("Make it Happen Specialist") == "generic"


@pytest.mark.parametrize("title", [
    "2027 Wealth Management Summer Data Analyst (4-16 months)", "IT Intern (May 2027) (4 - 8 months)",
])
def test_student_work_terms_are_not_graduate_jobs(filters, title):
    assert not filters.not_student_only(title)


def test_chip_design_is_not_an_ai_job(filters):
    assert not filters.title_not_excluded("ASIC Implementation Engineer, Low Power AI")


@pytest.mark.parametrize("title", [
    "Postdoctoral Researcher (Machine Learning for Multimodal Healthcare AI)",
    "Canada Research Chair (Tier 1 or Tier 2) in Cybersecurity (Engineering)", "Account Associate Cyber & Technology",
    "Legal Operations Associate, Compliance & Automation", "Reactor Physics Intern (Nuclear Engineering)",
    "Instrumentation and Control Engineering Intern", "Desktop Support Analyst - Tier 3",
])
def test_roles_the_feed_showed_that_are_not_for_him_are_excluded(filters, title):
    assert not filters.title_not_excluded(title)


@pytest.mark.parametrize("title, student", [
    ("2027 Capital Markets, COO Group, Data Analyst (8 months)", True), ("Data Analyst (4-16 months)", True),
    ("Software Developer (12 months)", False), ("Service Desk Analyst - Tier 1", False),
])
def test_a_months_work_term_marks_a_student_title(filters, title, student):
    assert filters.not_student_only(title) is (not student)
    assert filters.title_not_excluded(title) or "Tier" not in title
