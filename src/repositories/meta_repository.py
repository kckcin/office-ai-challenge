from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy.orm import Session

from src.db.models import MetaConnectionRow
from src.meta_credentials import MetaCredentials


class MetaRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_connection(self, owner: str) -> Optional[MetaConnectionRow]:
        return self.db.get(MetaConnectionRow, owner)

    def upsert_token(
        self,
        owner: str,
        meta_user_id: str,
        meta_user_name: str,
        access_token: str,
        token_expires_at: Optional[datetime] = None,
    ) -> MetaConnectionRow:
        row = self.get_connection(owner)
        if row:
            row.meta_user_id = meta_user_id
            row.meta_user_name = meta_user_name
            row.access_token = access_token
            row.token_expires_at = token_expires_at
            row.updated_at = datetime.now(timezone.utc)
        else:
            row = MetaConnectionRow(
                owner=owner,
                meta_user_id=meta_user_id,
                meta_user_name=meta_user_name,
                access_token=access_token,
                token_expires_at=token_expires_at,
            )
            self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def select_account(
        self,
        owner: str,
        ad_account_id: str,
        ad_account_name: str,
        page_id: str,
        page_name: str,
    ) -> MetaConnectionRow:
        row = self.get_connection(owner)
        if not row:
            raise ValueError("Meta account not connected.")
        row.ad_account_id = ad_account_id.replace("act_", "")
        row.ad_account_name = ad_account_name
        row.page_id = page_id
        row.page_name = page_name
        row.updated_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(row)
        return row

    def delete_connection(self, owner: str) -> None:
        row = self.get_connection(owner)
        if row:
            self.db.delete(row)
            self.db.commit()

    def get_credentials(self, owner: str) -> Optional[MetaCredentials]:
        row = self.get_connection(owner)
        if not row or not row.access_token:
            return None
        if not row.ad_account_id or not row.page_id:
            return None
        return MetaCredentials(
            access_token=row.access_token,
            ad_account_id=row.ad_account_id,
            page_id=row.page_id,
            ad_account_name=row.ad_account_name,
            page_name=row.page_name,
        )
