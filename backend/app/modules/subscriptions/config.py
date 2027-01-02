"""Everything an administrator can change about the free trial and its popup, as one validated document.

Stored in subscription_settings (draft and published). Texts may hold {credits}, {trial_credits}, {trial_days},
{days_left} and {plan}; the web app fills them with the viewer's own numbers (apps/web/src/lib/subscription-popup.ts).
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.core.config import settings
from app.modules.admin.pictures import Picture

State = Literal["new", "trial", "exhausted", "expired", "reminder"]
Group = Literal["new", "trial", "exhausted", "expired", "existing"]  # existing = free accounts older than trials
Feature = Literal["photoshoots", "uploads", "downloads", "tools", "models", "styles", "gallery"]
Device = Literal["desktop", "tablet", "mobile"]


def _destination(value: str) -> str:
    """A page of this site or an https address; never javascript: or a protocol-relative link."""
    value = value.strip()
    inside = value.startswith("/") and not value.startswith(("//", "/\\"))
    if value and not inside and not value.startswith("https://"):
        raise ValueError("Use a page like /credits or an https:// address")
    return value


Href = Annotated[str, Field(max_length=500), AfterValidator(_destination)]
Short = Annotated[str, Field(max_length=120)]
Long = Annotated[str, Field(max_length=400)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FeatureLine(Strict):
    text: Annotated[str, Field(min_length=1, max_length=120)]
    feature: Feature | None = None  # shown only while the trial includes it


class ButtonText(Strict):
    label: Short
    href: Href = ""


class Sections(Strict):
    label: bool = True
    credits: bool = True
    days: bool = True
    progress: bool = False
    features: bool = True
    plan: bool = False
    secondary: bool = True
    compare: bool = False
    footnote: bool = True


class Content(Strict):
    label: Short
    heading: Annotated[str, Field(min_length=1, max_length=120)]
    description: Long
    credits_title: Short
    credits_text: Long
    days_title: Short
    days_text: Long
    features_title: Short
    features: list[FeatureLine] = Field(max_length=12)
    primary: ButtonText
    secondary: ButtonText  # no destination = it closes the popup
    compare: ButtonText  # hidden until it has a destination
    footnote: Long
    sections: Sections


def _reminder() -> Content:
    return _content("{credits} Credits Left.", "Your images are ready. Each new image uses credits from this balance.",
                    features=[], features_title="", secondary="Keep creating", credits=False, progress=True,
                    plan=True).model_copy(update={"label": "CREDIT REMINDER", "days_title": "{days_left} Days Left"})


class Contents(Strict):
    new: Content
    trial: Content
    exhausted: Content
    expired: Content
    reminder: Content = Field(default_factory=_reminder)  # after a generation, while credits are left


class Images(Strict):
    desktop: Picture
    tablet: Picture | None = None  # None = the desktop picture
    mobile: Picture | None = None


class Plan(Strict):
    """The paid plan as the popup describes it. Empty until an administrator enters the real one: nothing is made up."""

    name: Short = ""
    price: Short = ""
    billing_cycle: Short = ""
    features: list[Short] = Field(default_factory=list, max_length=12)


class Trial(Strict):
    """Read when an account is created (credits, days, eligibility) and when it is used (everything else)."""

    enabled: bool = True
    credits: int = Field(default=20, ge=0, le=1000)
    days: int = Field(default=7, ge=1, le=365)
    blocked_domains: list[Annotated[str, Field(pattern=r"^[a-z0-9.-]+\.[a-z]{2,}$", max_length=200)]] = Field(
        default_factory=list, max_length=200)
    block_after_expiry: bool = True
    photoshoots: bool = True
    uploads: bool = True
    downloads: bool = True
    tools: list[Short] | None = None  # None = all of them
    styles: list[Short] | None = None
    models: list[uuid.UUID] | None = None


class Display(Strict):
    enabled: bool = True
    # visit = every login and every page refresh; session = once per login
    frequency: Literal["visit", "session", "first_login", "daily", "custom"] = "visit"
    every_days: int = Field(default=3, ge=1, le=365)
    after_generation: bool = True  # also show the credits left when new images are ready
    groups: list[Group] = ["new", "trial", "exhausted", "expired", "existing"]
    dismissible: bool = True
    overlay: int = Field(default=45, ge=0, le=90)  # percent
    blur: bool = True
    animation: Literal["rise", "fade", "none"] = "rise"


class Promotion(Strict):
    """Replaces the usual content for some groups between two moments."""

    id: uuid.UUID
    name: Annotated[str, Field(min_length=1, max_length=120)]
    enabled: bool = True
    starts_at: datetime
    ends_at: datetime
    groups: list[Group] = Field(min_length=1)
    content: Content

    @model_validator(mode="after")
    def _ordered(self):
        if self.starts_at.tzinfo is None or self.ends_at.tzinfo is None:
            raise ValueError("Dates need a time zone")
        if self.ends_at <= self.starts_at:
            raise ValueError("The end must be after the start")
        return self


class Config(Strict):
    contents: Contents
    images: Images
    plan: Plan = Plan()
    trial: Trial
    display: Display = Display()
    promotions: list[Promotion] = Field(default_factory=list, max_length=10)


def _content(heading: str, description: str, *, features: list[FeatureLine], features_title: str,
             secondary: str = "Continue with Free Trial", **sections: bool) -> Content:
    return Content(
        label="YOUR FREE TRIAL", heading=heading, description=description,
        credits_title="{credits} Free Credits", credits_text="",
        days_title="{days_left} Days of Free Access", days_text="Explore DrapeCam before choosing your subscription.",
        features_title=features_title, features=features,
        primary=ButtonText(label="Continue with Pro", href="/credits"), secondary=ButtonText(label=secondary),
        compare=ButtonText(label="Compare All Plans"), footnote="",
        sections=Sections(**sections),
    )


def default_config() -> Config:
    included = [
        FeatureLine(text="{trial_credits} free image generation credits"),
        FeatureLine(text="AI-powered fashion photoshoots", feature="photoshoots"),
        FeatureLine(text="Access to selected AI fashion models", feature="models"),
        FeatureLine(text="Garment uploads", feature="uploads"),
        FeatureLine(text="Selected photography styles and backgrounds", feature="styles"),
        FeatureLine(text="Access to generated image gallery", feature="gallery"),
        FeatureLine(text="Image downloads", feature="downloads"),
        FeatureLine(text="Selected image editing tools", feature="tools"),
    ]
    title = "What's included in your free trial:"
    return Config(
        contents=Contents(
            new=_content("Your Creativity Starts Here.",
                         "Experience AI-powered fashion photography with your {trial_days}-day free trial.",
                         features=included, features_title=title),
            trial=_content("Make the Most of Your Free Trial.", "Your next fashion story is one photoshoot away.",
                           features=included, features_title=title, progress=True).model_copy(
                update={"credits_title": "{credits} Credits Left", "days_title": "{days_left} Days Left"}),
            exhausted=_content("Your Free Credits Have Been Used.",
                               "Keep creating stunning fashion visuals by upgrading your plan.", features=[],
                               features_title="", secondary="Maybe later", days=False, plan=True).model_copy(
                update={"credits_title": "{credits} Credits Left", "credits_text": "Everything you made stays in your gallery."}),
            expired=_content("Your Free Trial Has Ended.",
                             "Your next photoshoot is just a few clicks away. Upgrade and keep creating.", features=[],
                             features_title="", secondary="Maybe later", credits=False, days=False, plan=True,
                             compare=True),
        ),
        images=Images(desktop=Picture(image="default", focus_x=50, focus_y=20, zoom=1)),
        trial=Trial(credits=min(1000, max(0, settings.signup_free_credits))),
    )
