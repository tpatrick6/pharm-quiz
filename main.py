from config import APP_MODE

if APP_MODE == "terminal":
    from ui.terminal import run
    run()
else:
    from ui.web import app
    app.run(host="0.0.0.0", port=5005, debug=True)