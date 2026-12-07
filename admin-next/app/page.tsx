import Link from "next/link";
import "./admin-landing.css";

export default function Home(){
  const backend=process.env.BACKEND_URL??"http://localhost:8000";
  return <main className="login"><section className="card login-card">
    <p className="eyebrow">KanakkuPro platform</p><h1>Admin workspace</h1>
    <p className="muted">One landing page for platform administrators. Authentication, staff authorization, sessions and MFA remain protected by the Django backend.</p>
    <div className="cards">
      <article><h2>Admin sign in</h2><p className="muted">Enter through the secure backend login and complete MFA.</p><a className="button" href={backend+"/admin/login/?next=/admin/"}>Sign in</a></article>
      <article><h2>Admin signup</h2><p className="muted">Request account help from an existing authorized administrator.</p><Link className="button secondary" href="/admin-portal/signup/">Account help</Link></article>
      <article><h2>Admin dashboard</h2><p className="muted">Open the separate operations dashboard after authentication.</p><Link className="button secondary" href="/admin-portal/">Open dashboard</Link></article>
    </div>
  </section></main>
}
