import streamlit as st
import pandas as pd
import plotly.express as px
import psycopg2
import bcrypt
import uuid
import smtplib
from email.message import EmailMessage

# ---------------------------------------------------
# DATABASE & EMAIL CONFIGURATION
# ---------------------------------------------------

@st.cache_resource
def init_connection():
    return psycopg2.connect(
        host=st.secrets["postgres"]["host"],
        database=st.secrets["postgres"]["database"],
        user=st.secrets["postgres"]["user"],
        password=st.secrets["postgres"]["password"],
        port=st.secrets["postgres"]["port"]
    )

def _send_via_gmail(to_email, subject, body, reply_to=None, html_body=None):
    gmail_user = st.secrets["email"]["gmail_user"]
    gmail_app_password = st.secrets["email"]["gmail_app_password"]

    msg = EmailMessage()
    msg["From"] = gmail_user
    msg["To"] = to_email
    msg["Subject"] = subject
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    with smtplib.SMTP("smtp.gmail.com", 587) as server:
        server.starttls()
        server.login(gmail_user, gmail_app_password)
        server.send_message(msg)


def send_approval_email(username, email, token):
    admin_email = st.secrets["email"]["admin_email"]
    app_url = st.secrets["email"]["app_url"]

    approve_link = f"{app_url}/?approve={token}"
    reject_link = f"{app_url}/?reject={token}"

    body = f"""A new user has requested access to the CSR Dashboard.

Username: {username}
Email: {email}

Approve: {approve_link}
Reject:  {reject_link}
"""

    html_body = f"""\
<html>
  <body style="font-family: Arial, sans-serif; color: #222; line-height: 1.5;">
    <p>A new user has requested access to the <strong>CSR Dashboard</strong>.</p>
    <table cellpadding="6" style="border-collapse: collapse; margin: 16px 0;">
      <tr><td style="color:#666;">Username</td><td><strong>{username}</strong></td></tr>
      <tr><td style="color:#666;">Email</td><td><strong>{email}</strong></td></tr>
    </table>
    <p>
      <a href="{approve_link}"
         style="display:inline-block; padding:12px 28px; background:#16a34a; color:#ffffff;
                text-decoration:none; border-radius:6px; font-weight:bold;">
        ✅ Approve
      </a>
      &nbsp;&nbsp;
      <a href="{reject_link}"
         style="display:inline-block; padding:12px 28px; background:#dc2626; color:#ffffff;
                text-decoration:none; border-radius:6px; font-weight:bold;">
        ❌ Reject
      </a>
    </p>
    <p style="font-size: 12px; color: #888; margin-top: 24px;">
      If the buttons don't work, copy these links into your browser:<br>
      Approve: {approve_link}<br>
      Reject: {reject_link}
    </p>
  </body>
</html>
"""

    try:
        _send_via_gmail(
            to_email=admin_email,
            subject="CSR Dashboard: New User Approval Required",
            body=body,
            html_body=html_body,
            reply_to=email,
        )
    except Exception as e:
        st.error(f"Error sending email: {e}")


def send_user_approved_email(username, user_email):
    admin_email = st.secrets["email"]["admin_email"]
    app_url = st.secrets["email"]["app_url"]

    body = f"""
    Hi {username},

    Good news — your CSR Dashboard account has been approved by the admin.
    You can now log in here: {app_url}

    Regards,
    CSR Dashboard Admin
    """

    try:
        _send_via_gmail(
            to_email=user_email,
            subject="CSR Dashboard: Your account has been approved",
            body=body,
            reply_to=admin_email,
        )
    except Exception as e:
        st.error(f"Error sending confirmation email: {e}")

# ---------------------------------------------------
# APPROVAL HANDLER (Runs on page load)
# ---------------------------------------------------

def handle_admin_approval():
    if "approve" in st.query_params:
        token = st.query_params["approve"]
        conn = init_connection()
        cur = conn.cursor()

        cur.execute(
            "UPDATE users SET is_approved = TRUE, approval_token = NULL "
            "WHERE approval_token = %s RETURNING username, email;",
            (token,),
        )
        updated_user = cur.fetchone()
        conn.commit()
        cur.close()

        if updated_user:
            approved_username, approved_email = updated_user
            send_user_approved_email(approved_username, approved_email)
            st.success(f"✅ User '{approved_username}' has been approved! A confirmation email has been sent to them.")
        else:
            st.error("❌ Invalid or expired approval link.")

        st.query_params.clear()
        if st.button("Go to Login"):
            st.rerun()
        st.stop()

    if "reject" in st.query_params:
        token = st.query_params["reject"]
        conn = init_connection()
        cur = conn.cursor()

        cur.execute(
            "DELETE FROM users WHERE approval_token = %s AND is_approved = FALSE "
            "RETURNING username, email;",
            (token,),
        )
        rejected_user = cur.fetchone()
        conn.commit()
        cur.close()

        if rejected_user:
            rejected_username, _ = rejected_user
            st.warning(f"🚫 User '{rejected_username}' has been rejected and removed.")
        else:
            st.error("❌ Invalid or expired rejection link (user may have already been approved or rejected).")

        st.query_params.clear()
        if st.button("Go to Login"):
            st.rerun()
        st.stop()

# ---------------------------------------------------
# AUTHENTICATION UI
# ---------------------------------------------------

def signup():
    st.title("📝 Sign Up")
    
    with st.form("signup_form"):
        username = st.text_input("Username")
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")
        confirm_password = st.text_input("Confirm Password", type="password")
        submitted = st.form_submit_button("Sign Up")
        
        if submitted:
            if password != confirm_password:
                st.error("Passwords do not match!")
                return
            if len(password) < 6:
                st.error("Password must be at least 6 characters.")
                return
                
            # Hash password and generate token
            hashed_pw = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
            token = str(uuid.uuid4())
            
            conn = init_connection()
            cur = conn.cursor()
            
            try:
                cur.execute(
                    "INSERT INTO users (username, email, password_hash, is_approved, approval_token) VALUES (%s, %s, %s, FALSE, %s)",
                    (username, email, hashed_pw, token)
                )
                conn.commit()
                send_approval_email(username, email, token)
                st.success("✅ Details are sent to admin. Please wait for approval.")
            except psycopg2.IntegrityError:
                st.error("❌ Username or Email already exists.")
                conn.rollback()
            finally:
                cur.close()

def login():
    st.title("🔐 CSR Dashboard Login")
    
    username = st.text_input("Username")
    password = st.text_input("Password", type="password")
    
    if st.button("Login"):
        conn = init_connection()
        cur = conn.cursor()
        cur.execute("SELECT password_hash, is_approved FROM users WHERE username = %s", (username,))
        user = cur.fetchone()
        cur.close()
        
        if user:
            stored_hash, is_approved = user
            if bcrypt.checkpw(password.encode('utf-8'), stored_hash.encode('utf-8')):
                if is_approved:
                    st.session_state["logged_in"] = True
                    st.session_state["username"] = username
                    st.rerun()
                else:
                    st.warning("⏳ Your account is pending admin approval. Please wait.")
            else:
                st.error("❌ Invalid username or password")
        else:
            st.error("❌ Invalid username or password")

def auth_routing():
    handle_admin_approval()
    
    choice = st.sidebar.radio("Navigation", ["Login", "Sign Up"])
    if choice == "Login":
        login()
    else:
        signup()

# ---------------------------------------------------
# MAIN CSR DASHBOARD (Your existing logic)
# ---------------------------------------------------

def dashboard():
    st.set_page_config(page_title="CSR Dashboard", layout="wide")

    username = st.session_state.get("username", "")
    st.sidebar.success(f"👋 Logged in as **{username}**")

    # ✅ Only Sachin can download anything
    can_download = (username == "sachin")

    # 🔒 For admin: hide ALL dataframe toolbars + built-in CSV buttons
    if not can_download:
        hide_toolbar_css = """
            <style>
                [data-testid="stElementToolbar"] { display: none !important; }
                button[title="Download as CSV"],
                button[aria-label="Download as CSV"] { display: none !important; }
            </style>
        """
        st.markdown(hide_toolbar_css, unsafe_allow_html=True)

    # Logout
    if st.sidebar.button("Logout"):
        st.session_state.clear()
        st.rerun()

    @st.cache_data
    def load_data():
        # Adjust file path as needed
        return pd.read_csv("merged_csr_data.csv")
    
    try:
        df = load_data()
    except FileNotFoundError:
        st.error("Dataset 'merged_csr_data.csv' not found.")
        st.stop()

    # Sidebar filters
    st.sidebar.header("📊 CSR Dashboard Filters")
    companies = sorted(df["Company"].unique())
    selected_company = st.sidebar.selectbox("Select Company", companies)

    filtered = df[df["Company"] == selected_company]

    years = sorted(filtered["Year"].unique())
    selected_years = st.sidebar.multiselect(
        "Select Year(s)", years, default=years
    )

    filtered = filtered[filtered["Year"].isin(selected_years)]

    # KPIs
    total_spent = filtered["Amount_Spent_Cr"].sum()
    total_projects = filtered["Project"].nunique()
    total_states = filtered["State"].nunique()

    st.markdown(f"## 🏢 {selected_company}")

    col1, col2, col3 = st.columns(3)
    col1.metric("💰 Total Spent (Cr)", f"{total_spent:,.2f}")
    col2.metric("📁 Projects", total_projects)
    col3.metric("🌍 States Covered", total_states)

    st.divider()

    if can_download:
        chart_config = {"displaylogo": False}
    else:
        chart_config = {
            "displaylogo": False,
            "modeBarButtonsToRemove": ["toImage"]
        }

    tab1, tab2, tab3 = st.tabs([
        "📈 Year-wise Spend",
        "🏭 Sector-wise",
        "🗺️ State-wise Spend (with sectors)"
    ])

    with tab1:
        yearly = filtered.groupby("Year")["Amount_Spent_Cr"].sum().reset_index().sort_values("Year")
        fig1 = px.bar(yearly, x="Year", y="Amount_Spent_Cr", title="Year-wise CSR Spend", text_auto=True, color_discrete_sequence=["#ffa600"])
        fig1.update_yaxes(dtick=50)
        st.plotly_chart(fig1, use_container_width=True, config=chart_config)

    with tab2:
        sector = filtered.groupby("Sector")["Amount_Spent_Cr"].sum().reset_index().sort_values("Amount_Spent_Cr", ascending=False)
        fig2 = px.bar(sector, x="Sector", y="Amount_Spent_Cr", title="Sector-wise CSR Spend", text_auto=True, color_discrete_sequence=["#bc5090"])
        st.plotly_chart(fig2, use_container_width=True, config=chart_config)

    with tab3:
        if {"State", "Sector"}.issubset(filtered.columns):
            state_agg = (
                filtered.groupby("State")
                .agg(
                    Amount_Spent_Cr=("Amount_Spent_Cr", "sum"),
                    Sectors_List=("Sector", lambda x: ", ".join(sorted(x.dropna().unique())))
                ).reset_index().sort_values("Amount_Spent_Cr", ascending=False)
            )
            fig3 = px.bar(
                state_agg, x="State", y="Amount_Spent_Cr", title="State-wise CSR Spend", text_auto=True, 
                color_discrete_sequence=["#FF6B45"], hover_data={"State": True, "Amount_Spent_Cr": ':.2f', "Sectors_List": True}
            )
            fig3.update_layout(showlegend=False)
            fig3.update_yaxes(dtick=20)
            st.plotly_chart(fig3, use_container_width=True, config=chart_config)

    st.divider()
    st.subheader("📋 Filtered Data")
    st.dataframe(filtered, use_container_width=True, hide_index=True)

    if can_download:
        st.download_button(
            label="📥 Download Filtered Data (CSV)",
            data=filtered.to_csv(index=False).encode("utf-8"),
            file_name=f"{selected_company}_CSR_Data.csv",
            mime="text/csv",
        )

# ---------------------------------------------------
# APP FLOW CONTROL
# ---------------------------------------------------

if "logged_in" not in st.session_state:
    st.session_state["logged_in"] = False

if st.session_state["logged_in"]:
    dashboard()
else:
    auth_routing()