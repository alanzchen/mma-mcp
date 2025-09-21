(* ::Package::*)(* \
=====================================*)(*Wolfram Language Notebook API\
 Server*)(* =====================================*)
Needs["ChristopherWolfram`WebServer`"];

(* =====================================*)
(*1. Get list of all open notebooks and their UUIDs*)
listNBAPI = 
  APIFunction[{}, Module[{notebooks, result}, notebooks = Notebooks[];
    result = Table[
      opt = Developer`NotebookInformation[nb];
      {
       "WindowTitle" -> ("WindowTitle"  /. opt),
       "ExpressionUUID" -> ("ExpressionUUID" /. opt)
       },
      {nb, Notebooks[]}];
    ExportString[result, "JSON"] &
    ]];

(* =====================================*)
(*2. Create a new notebook and return its UUID*)
createNBAPI = APIFunction[{}, Module[{nb, uuid}, nb = CreateDocument[];
     uuid = 
      Lookup[Developer`NotebookInformation[nb], "ExpressionUUID", 
       "Unknown"];
     ExportString[<|"NotebookObject" -> ToString[nb], 
       "ExpressionUUID" -> uuid|>, "JSON"]] &];

(* =====================================*)
(*3. Find a notebook by its NotebookUUID*)
findNotebookByUUID[uuid_String] := 
  SelectFirst[Notebooks[], 
   Lookup[Developer`NotebookInformation[#], "ExpressionUUID", ""] === 
     uuid &, Missing["NotFound"]];

(* =====================================*)
(*4. Insert a new input cell after a cell with specific ExpressionUUID\
*)
insertCellAPI = 
  APIFunction[{"notebookUUID" -> "String", "afterCellUUID" -> "String",
     "content" -> "String"}, 
   Module[{nb, afterCell, newCell, anchorId}, 
     nb = findNotebookByUUID[#notebookUUID];
     If[MissingQ[nb], Return["Notebook not found"]];
     anchorId = StringTrim[#afterCellUUID];
     afterCell = 
      If[anchorId === "", None, 
       SelectFirst[Cells[nb], 
        Lookup[Developer`CellInformation[#], "ExpressionUUID", ""] === 
          anchorId &, Missing["NotFound"]]];
     newCell = Cell[#content, "Input", ExpressionUUID -> CreateUUID[]];
     Which[
      afterCell === None,
      SelectionMove[nb, After, Notebook];
      NotebookWrite[nb, newCell];
      "Inserted",
      MissingQ[afterCell],
      "Reference cell not found",
      True,
      NotebookWrite[nb, newCell, After[afterCell]];
      "Inserted"
      ]
     ] &];

(* =====================================*)
(*5. Update the content of an input cell by ExpressionUUID*)
updateCellAPI = 
  APIFunction[{"notebookUUID" -> "String", "cellUUID" -> "String", 
    "content" -> "String"}, 
   Module[{nb, targetCell}, nb = findNotebookByUUID[#notebookUUID];
     If[MissingQ[nb], Return["Notebook not found"]];
     targetCell = 
      SelectFirst[Cells[nb], 
       Lookup[Developer`CellInformation[#], "ExpressionUUID", 
          ""] === #cellUUID &, Missing["NotFound"]];
     If[MissingQ[targetCell], Return["Cell not found"]];
     NotebookWrite[targetCell, Cell[#content, "Input"]];
     "Updated"] &];

(* =====================================*)
(*6. Delete a cell by ExpressionUUID*)
deleteCellAPI = 
  APIFunction[{"notebookUUID" -> "String", "cellUUID" -> "String"}, 
   Module[{nb, targetCell}, nb = findNotebookByUUID[#notebookUUID];
     If[MissingQ[nb], Return["Notebook not found"]];
     targetCell = 
      SelectFirst[Cells[nb], 
       Lookup[Developer`CellInformation[#], "ExpressionUUID", 
          ""] === #cellUUID &, Missing["NotFound"]];
     If[MissingQ[targetCell], Return["Cell not found"]];
     NotebookDelete[targetCell];
     "Deleted"] &];

(* =====================================*)
(*7. Evaluate a cell by ExpressionUUID*)
evalCellAPI = 
  APIFunction[{"notebookUUID" -> "String", "cellUUID" -> "String"}, 
   Module[{nb, targetCell}, nb = findNotebookByUUID[#notebookUUID];
     If[MissingQ[nb], Return["Notebook not found"]];
     targetCell = 
      SelectFirst[Cells[nb], 
       Lookup[Developer`CellInformation[#], "ExpressionUUID", 
          ""] === #cellUUID &, Missing["NotFound"]];
     If[MissingQ[targetCell], Return["Cell not found"]];
     SelectionMove[targetCell, Before, Cell];
     SelectionEvaluate[targetCell];
     "Evaluated"] &];

(* =====================================*)
(*8. Export notebook contents as JSON*)
getNotebookCellsJSON[notebook_, outputFile_ : None] := 
  Module[{cellObjects, result}, cellObjects = Cells[notebook];
   result = 
    Table[Module[{cellExpr, exprUUID, cellType, executedQ, content, 
       cellTags, initQ, cellStyle, opts}, 
      cellExpr = NotebookRead[cell];
      opts = Options[cell];
      exprUUID = 
       Lookup[Developer`CellInformation[cell], "ExpressionUUID", 
        "Unknown"];
      cellStyle = 
       Replace[cellExpr, {Cell[_, style_String, ___] :> style, _ :> 
          "Unknown"}];
      cellType = 
       Which[cellStyle === "Input", "In", cellStyle === "Output", 
        "Out", True, "Other"];
      executedQ = MemberQ[{"In", "Out"}, cellType];
      content = 
       First[FrontEndExecute[
         FrontEnd`ExportPacket[cellExpr, "PlainText"]]];
      cellTags = 
       Replace[Lookup[opts, CellTags, None], {None -> {}, 
         s_String :> {s}, l_List :> l, _ :> {}}];
      initQ = TrueQ@Lookup[opts, InitializationCell, False];
      exprUUID -> <|"ExpressionUUID" -> exprUUID, 
        "CellTags" -> cellTags, "CellStyle" -> cellStyle, 
        "InitializationCell" -> initQ, "Executed" -> executedQ, 
        "Type" -> cellType, "Content" -> content|>], {cell, 
      cellObjects}];
   If[outputFile === None, 
    ExportString[Values[Association @@ result], "JSON", 
     "Compact" -> False], 
    Export[outputFile, Values[Association @@ result], "JSON"];
    Null]];

exportJSONAPI = 
  APIFunction[{"notebookUUID" -> "String"}, 
   Module[{nb = findNotebookByUUID[#notebookUUID]}, 
     If[MissingQ[nb], Return["Notebook not found"]];
     getNotebookCellsJSON[nb]] &];

(* =====================================*)
(*9. Test APIs (math and echo)*)
func = APIFunction[{"exp" -> "String"}, ToExpression[#exp] &];

echo = APIFunction[{"exp" -> "String"}, Echo[#exp] &];

(* =====================================*)
(*10. Set up the URL dispatcher*)
dispatcher = 
  URLDispatcher[{"/api" -> func, "/echo" -> echo, 
    "/listNotebooks" -> listNBAPI, "/createNotebook" -> createNBAPI, 
    "/insertCell" -> insertCellAPI, "/updateCell" -> updateCellAPI, 
    "/deleteCell" -> deleteCellAPI, "/evaluateCell" -> evalCellAPI, 
    "/exportNotebookJSON" -> exportJSONAPI}];

(* =====================================*)
(*11. Start the server on port 3000*)
StartWebServer[dispatcher, 3000];
