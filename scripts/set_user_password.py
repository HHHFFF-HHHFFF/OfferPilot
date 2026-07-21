"""为 OfferPilot 用户设置或重置密码的命令行工具。"""

from __future__ import annotations

import argparse
import getpass

from auth.service import AuthService, AuthSettings
from storage.auth_repository import AuthRepository
from storage.support_repository import SupportRepository


def main() -> None:
    parser = argparse.ArgumentParser(description="为 OfferPilot 用户设置或重置登录密码")
    parser.add_argument("user_id", help="用户 ID，例如 candidate 或 demo")
    parser.add_argument("--password", help="新密码（至少 8 位）；不传则交互输入")
    parser.add_argument("--role", choices=("member", "admin"), default="admin", help="账户角色")
    args = parser.parse_args()

    support_repo = SupportRepository()
    support_repo.seed_business_data()
    if support_repo.get_user(args.user_id) is None:
        support_repo.upsert_user(args.user_id, args.user_id)

    password = args.password or getpass.getpass(f"请输入用户 {args.user_id} 的密码（至少 8 位）：")
    auth_service = AuthService(
        AuthRepository(support_repo.database_path),
        AuthSettings(jwt_secret="local-password-management-placeholder-secret-32"),
    )
    auth_service.set_password(args.user_id, password, role=args.role)
    print(f"已更新用户 {args.user_id} 的密码与角色（role={args.role}）。")


if __name__ == "__main__":
    main()
