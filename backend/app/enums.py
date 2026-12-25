from enum import StrEnum


class Reason(StrEnum):
    UNREACHABLE = "CUSTOMER_NOT_REACHABLE"
    ADDRESS = "ADDRESS_ISSUE"
    FUTURE_DELIVERY = "FUTURE_DELIVERY_REQUESTED"
    REFUSED = "CUSTOMER_REFUSED"
    COD_NOT_READY = "COD_NOT_READY"


class Language(StrEnum):
    EN = "en"
    HI = "hi"
    HINGLISH = "hinglish"
    TA = "ta"


class ConversationState(StrEnum):
    NEW = "NEW"
    AWAITING_CUSTOMER = "AWAITING_CUSTOMER"
    COLLECTING_DETAILS = "COLLECTING_DETAILS"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    EXECUTING_ACTION = "EXECUTING_ACTION"
    RESOLVED = "RESOLVED"
    HUMAN_HANDOFF = "HUMAN_HANDOFF"
    OPTED_OUT = "OPTED_OUT"
    CLOSED_POLITELY = "CLOSED_POLITELY"
    RTO_CONFIRMED = "RTO_CONFIRMED"


class Owner(StrEnum):
    AGENT = "AGENT"
    HUMAN = "HUMAN"


class Actor(StrEnum):
    CUSTOMER = "CUSTOMER"
    AGENT = "AGENT"
    HUMAN = "HUMAN"
    SYSTEM = "SYSTEM"


class Action(StrEnum):
    REATTEMPT = "reattempt"
    ADDRESS_UPDATE = "address_update"
    PREPAID = "prepaid"
    RTO = "rto"
    OPT_OUT = "opt_out"


class OperationState(StrEnum):
    PENDING = "PENDING"
    IN_FLIGHT = "IN_FLIGHT"
    UNKNOWN = "UNKNOWN"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class ReminderState(StrEnum):
    PENDING = "PENDING"
    SENT = "SENT"
    CANCELLED = "CANCELLED"
