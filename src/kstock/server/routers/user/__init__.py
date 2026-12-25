"""使用者狀態路由（`/api/v2/user`）：自選股與版面、偏好、線條、線條改動事件；只看得到登入者自己的。"""

from fastapi import APIRouter

from kstock.server.routers.user import documents, drawings, events

router = APIRouter()  # 前綴由各子路由自帶：巢狀 include 的前綴不會出現在 scope["route"].path（指標與日誌用它當標籤）
for _module in (documents, drawings, events):
    router.include_router(_module.router)
