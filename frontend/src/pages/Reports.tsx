import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, type EvaluationResult, parseScore } from "@/services/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

const riskVariant = (risk: string) => {
  if (risk === "HIGH") return "destructive" as const;
  if (risk === "MEDIUM") return "secondary" as const;
  return "default" as const;
};

const decisionVariant = (d: string) => d === "ACCEPT" ? "default" as const : "destructive" as const;

const Reports = () => {
  const [reports, setReports] = useState<EvaluationResult[]>([]);
  const [loading, setLoading] = useState(true);
  const navigate = useNavigate();

  useEffect(() => {
    api.getReports().then(setReports).finally(() => setLoading(false));
  }, []);

  return (
    <div>
      <div className="mb-6">
        <h2 className="text-2xl font-bold text-foreground">Reports</h2>
        <p className="text-sm text-muted-foreground">View detailed evaluation reports for all submissions</p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>All Submissions</CardTitle>
        </CardHeader>
        <CardContent>
          {loading ? (
            <div className="space-y-3">
              {[1, 2, 3].map(i => <div key={i} className="h-12 animate-pulse rounded bg-muted" />)}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Student ID</TableHead>
                    <TableHead>File</TableHead>
                    <TableHead>Academic Score</TableHead>
                    <TableHead>Lexical Plag.</TableHead>
                    <TableHead>Risk Level</TableHead>
                    <TableHead>AI Prediction</TableHead>
                    <TableHead>Decision</TableHead>
                    <TableHead>Date</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {reports.map(r => (
                    <TableRow
                      key={r._id}
                      className="cursor-pointer hover:bg-secondary"
                      onClick={() => navigate(`/reports/${r._id}`)}
                    >
                      <TableCell className="font-semibold">{r["Student ID"]}</TableCell>
                      <TableCell className="text-muted-foreground">{r.Metadata.file}</TableCell>
                      <TableCell className="font-semibold">{r["Academic score"]}</TableCell>
                      <TableCell>
                        <span className={parseScore(r.Plagiarism.Lexical) > 30 ? "font-semibold text-danger" : ""}>
                          {r.Plagiarism.Lexical}
                        </span>
                      </TableCell>
                      <TableCell>
                        <Badge variant={riskVariant(r["Plagiarism risk level"])}>{r["Plagiarism risk level"]}</Badge>
                      </TableCell>
                      <TableCell>
                        <span className={r["AI prediction"] === "AI" ? "font-semibold text-danger" : "text-muted-foreground"}>
                          {r["AI prediction"]}
                        </span>
                      </TableCell>
                      <TableCell>
                        <Badge variant={decisionVariant(r["Final decision"])}>{r["Final decision"]}</Badge>
                      </TableCell>
                      <TableCell className="text-muted-foreground text-sm">{r.Metadata.processed_at}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
};

export default Reports;
