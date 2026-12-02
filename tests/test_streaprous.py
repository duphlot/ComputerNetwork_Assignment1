from daemon import StreapRous

app = StreapRous()


@app.route("/hello", methods=["GET"])
def hello(headers, body):
    return {"message": "hi"}


print("routes:", list(app.routes))
if ("GET", "/hello") not in app.routes:
    raise ValueError("no route")
print("call /hello:", app.routes[("GET", "/hello")]({}, ""))
