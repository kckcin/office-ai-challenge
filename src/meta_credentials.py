from dataclasses import dataclass
from typing import Optional


@dataclass
class MetaCredentials:
    access_token: str
    ad_account_id: str
    page_id: str
    ad_account_name: Optional[str] = None
    page_name: Optional[str] = None

    @property
    def ad_account_path(self) -> str:
        account_id = self.ad_account_id.strip()
        if account_id.startswith("act_"):
            return account_id
        return f"act_{account_id}"
