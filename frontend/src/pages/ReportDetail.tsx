import { useEffect, useState } from "react";
import { useParams, useNavigate } from "react-router-dom";
import { api, type EvaluationResult, parseScore } from "@/services/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ArrowLeft, Clock, Cpu, FileText, ShieldAlert, UserCheck, Brain } from "lucide-react";
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
  PieChart, Pie, Cell, RadarChart, Radar, PolarGrid, PolarAngleAxis, PolarRadiusAxis,
} from "recharts";

const ReportDetail = () => {
  const { id } = useParams<{ id: string }>();
  const [report, setReport] = useState<EvaluationResult | null>(null);
  const [loading, setLoading] = useState(true);
  const navigate = useNavigate();

  useEffect(() => {
    if (id) api.getReportDetail(id).then(setReport).finally(() => setLoading(false));
  }, [id]);

  if (loading) return <div className="space-y-4">{[1, 2, 3].map(i => <div key={i} className="h-32 animate-pulse rounded-lg bg-muted" />)}</div>;
  if (!report) return <p className="text-muted-foreground">Report not found</p>;

  const lexical = parseScore(report.Plagiarism.Lexical);
  const structural = parseScore(report.Plagiarism.Structural);
  const repoSim = parseScore(report.Plagiarism["Research repository"]);
  const crossSim = report["Cross-student similarity"] !== "No significant match"
    ? parseScore(report["Cross-student similarity"]) : 0;
  const academicScore = parseScore(report["Academic score"]);

  const plagiarismBarData = [
    { name: "Lexical", value: lexical },
    { name: "Structural", value: structural },
    { name: "Research Repo", value: repoSim },
    { name: "Cross-Student", value: crossSim },
  ];

  const pieData = [
    { name: "Original", value: Math.max(0, 100 - Math.max(lexical, structural, repoSim, crossSim)) },
    { name: "Plagiarism Indicators", value: Math.max(lexical, structural, repoSim, crossSim) },
  ];

  const radarData = [
    { metric: "Lexical", score: 100 - lexical },
    { metric: "Structural", score: 100 - structural },
    { metric: "Originality", score: 100 - repoSim },
    { metric: "Uniqueness", score: 100 - crossSim },
    { metric: "Academic", score: academicScore * 10 },
  ];

  const riskColor = report["Plagiarism risk level"] === "HIGH" ? "text-danger" : report["Plagiarism risk level"] === "MEDIUM" ? "text-warning" : "text-success";
  const riskVariant = report["Plagiarism risk level"] === "HIGH" ? "destructive" as const : report["Plagiarism risk level"] === "MEDIUM" ? "secondary" as const : "default" as const;
  const decisionVariant = report["Final decision"] === "ACCEPT" ? "default" as const : "destructive" as const;

  return (
    <div className="space-y-6">
      <Button variant="ghost" onClick={() => navigate("/reports")} className="gap-2">
        <ArrowLeft className="h-4 w-4" /> Back to Reports
      </Button>

      {/* Header Card */}
      <Card>
        <CardContent className="p-6">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <h2 className="text-2xl font-bold text-foreground">{report["Student ID"]}</h2>
              <p className="mt-1 text-sm text-muted-foreground">
                <FileText className="mr-1 inline h-3 w-3" />{report.Metadata.file} · {report.Metadata.processed_at}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <div className="rounded-lg bg-secondary px-4 py-2 text-center">
                <p className="text-2xl font-bold text-foreground">{report["Academic score"]}</p>
                <p className="text-xs text-muted-foreground">Academic Score</p>
              </div>
              <Badge variant={riskVariant} className="text-sm px-3 py-1">{report["Plagiarism risk level"]} RISK</Badge>
              <Badge variant={decisionVariant} className="text-sm px-3 py-1">{report["Final decision"]}</Badge>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Key Metrics Row */}
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
        {[
          { label: "OCR Confidence", value: report["OCR confidence"], icon: Cpu },
          { label: "Lexical Plag.", value: report.Plagiarism.Lexical, icon: ShieldAlert },
          { label: "Structural Plag.", value: report.Plagiarism.Structural, icon: ShieldAlert },
          { label: "Research Repo", value: report.Plagiarism["Research repository"], icon: FileText },
          { label: "Cross-Student", value: report["Cross-student similarity"], icon: UserCheck },
          { label: "AI Prediction", value: report["AI prediction"], icon: Brain },
        ].map(({ label, value, icon: Icon }) => (
          <Card key={label}>
            <CardContent className="p-4">
              <div className="flex items-center gap-2 text-muted-foreground mb-1">
                <Icon className="h-3.5 w-3.5" />
                <p className="text-xs">{label}</p>
              </div>
              <p className="text-sm font-semibold text-foreground">{value}</p>
            </CardContent>
          </Card>
        ))}
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader><CardTitle>Plagiarism Breakdown</CardTitle></CardHeader>
          <CardContent>
            <ResponsiveContainer width="100%" height={300}>
              <BarChart data={plagiarismBarData}>
                <CartesianGrid strokeDasharray="3 3" stroke="hsl(214,32%,91%)" />
                <XAxis dataKey="name" tick={{ fontSize: 12 }} />
                <YAxis domain={[0, 100]} unit="%" />
                <Tooltip formatter={(v: number) => `${v.toFixed(1)}%`} />
                <Bar dataKey="value" radius={[4, 4, 0, 0]} name="Score">
                  {plagiarismBarData.map((entry, i) => (
                    <Cell key={i} fill={entry.value > 50 ? "hsl(0,72%,51%)" : entry.value > 25 ? "hsl(38,92%,50%)" : "hsl(142,71%,45%)"} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>

        <Card>
          <CardHeader><CardTitle>Originality Overview</CardTitle></CardHeader>
          <CardContent className="flex flex-col items-center">
            <ResponsiveContainer width="100%" height={250}>
              <PieChart>
                <Pie data={pieData} cx="50%" cy="50%" innerRadius={60} outerRadius={100} dataKey="value" label={({ name, value }) => `${name}: ${value.toFixed(0)}%`}>
                  <Cell fill="hsl(142,71%,45%)" />
                  <Cell fill="hsl(0,84%,60%)" />
                </Pie>
                <Tooltip formatter={(v: number) => `${v.toFixed(1)}%`} />
              </PieChart>
            </ResponsiveContainer>
            <p className={`text-lg font-semibold ${riskColor}`}>
              {report["Plagiarism risk level"]} Plagiarism Risk
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader><CardTitle>Quality Radar</CardTitle></CardHeader>
          <CardContent>
            <ResponsiveContainer width="100%" height={300}>
              <RadarChart data={radarData}>
                <PolarGrid stroke="hsl(214,32%,91%)" />
                <PolarAngleAxis dataKey="metric" tick={{ fontSize: 12 }} />
                <PolarRadiusAxis angle={30} domain={[0, 100]} />
                <Radar name="Score" dataKey="score" stroke="hsl(213,52%,24%)" fill="hsl(213,52%,24%)" fillOpacity={0.3} />
              </RadarChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>

        {/* Details Card */}
        <Card>
          <CardHeader><CardTitle>Analysis Details</CardTitle></CardHeader>
          <CardContent className="space-y-4">
            <div className="rounded-lg bg-secondary/50 p-4">
              <p className="text-xs font-semibold text-muted-foreground mb-1">WRITING FEEDBACK</p>
              <p className="text-sm text-foreground">{report["Writing feedback"]}</p>
            </div>

            {report["Most similar student"] !== "N/A" && (
              <div className="rounded-lg border border-warning/30 bg-warning/5 p-4">
                <p className="text-xs font-semibold text-warning mb-1">CROSS-STUDENT MATCH</p>
                <p className="text-sm text-foreground">
                  {report["Cross-student similarity"]} similarity with <span className="font-semibold">{report["Most similar student"]}</span>
                </p>
              </div>
            )}

            <div className="rounded-lg bg-secondary/50 p-4">
              <p className="text-xs font-semibold text-muted-foreground mb-1">METADATA</p>
              <div className="grid grid-cols-2 gap-2 text-sm">
                <div><span className="text-muted-foreground">Engine:</span> <span className="text-foreground">{report.Metadata.engine_version}</span></div>
                <div><span className="text-muted-foreground">Hybrid mode:</span> <span className="text-foreground">{report.Metadata.hybrid_mode ? "Yes" : "No"}</span></div>
                <div className="flex items-center gap-1">
                  <Clock className="h-3 w-3 text-muted-foreground" />
                  <span className="text-muted-foreground">Processing:</span>
                  <span className="text-foreground">{report.Metadata.processing_time_sec}s</span>
                </div>
              </div>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
};

export default ReportDetail;
