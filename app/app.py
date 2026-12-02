from flask import Flask, render_template

# Create the Flask application
app = Flask(__name__)


# Define the homepage route
@app.route("/")
def home():
    """Render the AuraCare homepage template."""
    return render_template("index.html")
