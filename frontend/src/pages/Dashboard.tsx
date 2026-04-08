import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@/services/api";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { FileText, CheckCircle, AlertTriangle, AlertOctagon } from "lucide-react";

interface Stats {
  total_submissions: number;
  accepted: number;
  review_required: number;
  high_plagiarism: number;
}

const Dashboard = () => {
  const [stats, setStats] = useState<Stats | null>(null);
  const [loading, setLoading] = useState(true);
  const navigate = useNavigate();

  useEffect(() => {
    api.getDashboardStats().then(setStats).finally(() => setLoading(false));
  }, []);

  const statCards = stats
    ? [
        { label: "Total Submissions", value: stats.total_submissions, icon: FileText, color: "text-primary", bgColor: "bg-secondary" },
        { label: "Accepted", value: stats.accepted, icon: CheckCircle, color: "text-success", bgColor: "bg-success/10" },
        { label: "Review Required", value: stats.review_required, icon: AlertTriangle, color: "text-warning", bgColor: "bg-warning/10" },
        { label: "High Plagiarism", value: stats.high_plagiarism, icon: AlertOctagon, color: "text-danger", bgColor: "bg-danger/10" },
      ]
    : [];

  return (
    <div>
      <div className="mb-6">
        <h2 className="text-2xl font-bold text-foreground">Dashboard</h2>
        <p className="text-sm text-muted-foreground">Overview of evaluation activities and submissions</p>
      </div>

      {loading ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {[1, 2, 3, 4].map(i => (
            <Card key={i} className="animate-pulse">
              <CardContent className="p-6"><div className="h-16 rounded bg-muted" /></CardContent>
            </Card>
          ))}
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {statCards.map(({ label, value, icon: Icon, color, bgColor }) => (
            <Card key={label}>
              <CardContent className="flex items-center justify-between p-6">
                <div>
                  <p className="text-sm text-muted-foreground">{label}</p>
                  <p className="mt-1 text-3xl font-bold text-foreground">{value.toLocaleString()}</p>
                </div>
                <div className={`flex h-10 w-10 items-center justify-center rounded-full ${bgColor}`}>
                  <Icon className={`h-5 w-5 ${color}`} />
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      <div className="mt-8">
        <Button onClick={() => navigate("/evaluation")}>Start New Evaluation</Button>
      </div>
    </div>
  );
};

export default Dashboard;
