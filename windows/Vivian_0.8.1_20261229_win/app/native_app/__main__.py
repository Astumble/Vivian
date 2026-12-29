"""python -m native_app 入口：转给 launch.py（默认/回退策略）。"""

from native_app.launch import main

raise SystemExit(main())
